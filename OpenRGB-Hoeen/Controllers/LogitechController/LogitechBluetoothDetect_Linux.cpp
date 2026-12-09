/*---------------------------------------------------------*\
| LogitechBluetoothDetect_Linux.cpp                         |
|                                                           |
|   Detector for Logitech devices connected over Bluetooth  |
|                                                           |
|   Over Bluetooth, Logitech devices speak the same HID++   |
|   2.0 as over their cable or receiver, in long reports    |
|   (vendor collection 0xFF43/0x0202 on the device's        |
|   hidraw node; Linux' hid-logitech-hidpp passes them on). |
|   Their Bluetooth product ids are not the USB ones, and   |
|   there is no list of them, so every Logitech Bluetooth   |
|   device is asked: the generic HID++ device keeps those   |
|   with the RGB effects feature (0x8070/0x8071) and LEDs.  |
|                                                           |
|   OpenRGB's hotplug does not cover these devices, so a    |
|   watcher adds them when they connect and removes them    |
|   when they go, like the Razer Bluetooth detector.        |
|                                                           |
|   This file is part of the OpenRGB project                |
|   SPDX-License-Identifier: GPL-2.0-or-later               |
\*---------------------------------------------------------*/

#include <condition_variable>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <string>
#include <thread>
#include <hidapi.h>
#include "DetectionManager.h"
#include "LogManager.h"
#include "LogitechProtocolCommon.h"
#include "LogitechLightspeedController.h"
#include "RGBController_LogitechLightspeed.h"

#define LOGITECH_BLUETOOTH_VID          0x046D
#define LOGITECH_BLE_HIDPP_PAGE         0xFF43
#define LOGITECH_BLE_HIDPP_LONG         0x0202
#define LOGITECH_BLUETOOTH_WATCH_SECONDS 3

/*---------------------------------------------------------*\
| In LogitechControllerDetect.cpp: a HID++ device from its  |
| opened usages, if it has RGB effects and LEDs             |
\*---------------------------------------------------------*/
DetectedControllers CreateLogitechLightspeedDevice(char *path, usages device_usages, uint8_t device_index, uint16_t pid, bool wireless, std::shared_ptr<std::mutex> mutex_ptr);

struct LogitechBluetoothDevice
{
    std::string     path;
    unsigned short  product_id;
};

/*---------------------------------------------------------*\
| The HID++ collections of Logitech devices on Bluetooth    |
\*---------------------------------------------------------*/
static std::vector<LogitechBluetoothDevice> ListLogitechBluetoothDevices()
{
    std::vector<LogitechBluetoothDevice>    devices;
    std::set<std::string>                   seen;
    hid_device_info*                        infos   = hid_enumerate(LOGITECH_BLUETOOTH_VID, 0);

    for(hid_device_info* info = infos; info != NULL; info = info->next)
    {
        if(info->bus_type != HID_API_BUS_BLUETOOTH
        || info->usage_page != LOGITECH_BLE_HIDPP_PAGE
        || info->usage != LOGITECH_BLE_HIDPP_LONG
        || info->path == NULL
        || seen.count(info->path) > 0)
        {
            continue;
        }

        seen.insert(info->path);
        devices.push_back({info->path, info->product_id});
    }

    hid_free_enumeration(infos);

    return(devices);
}

/*---------------------------------------------------------*\
| A controller for the device, or none when it has no RGB   |
\*---------------------------------------------------------*/
static RGBController* CreateLogitechBluetoothController(const LogitechBluetoothDevice& device)
{
    hid_device* dev = hid_open_path(device.path.c_str());

    if(dev == NULL)
    {
        return(NULL);
    }

    usages device_usages;
    device_usages.emplace((uint8_t)2, dev);

    /*-----------------------------------------------------*\
    | The device index of a device on its own (not behind a |
    | receiver) is 0xFF; the generic device closes the      |
    | handle when it gives up                               |
    \*-----------------------------------------------------*/
    std::string         path        = device.path;
    DetectedControllers controllers = CreateLogitechLightspeedDevice(path.data(), device_usages, LOGITECH_DEFAULT_DEVICE_INDEX, device.product_id, false, nullptr);

    if(controllers.empty())
    {
        return(NULL);
    }

    LOG_INFO("[Logitech Bluetooth] %s connected", controllers[0]->GetName().c_str());

    return(controllers[0]);
}

class LogitechBluetoothWatcher
{
public:
    ~LogitechBluetoothWatcher()
    {
        {
            std::lock_guard<std::mutex> lock(mutex);
            running = false;
        }
        wake.notify_all();

        if(thread.joinable())
        {
            thread.join();
        }
    }

    void Start()
    {
        std::lock_guard<std::mutex> lock(mutex);

        if(!running)
        {
            running = true;
            thread  = std::thread(&LogitechBluetoothWatcher::Run, this);
        }
    }

    /*-----------------------------------------------------*\
    | What a detection run found: the watcher takes over    |
    \*-----------------------------------------------------*/
    void Remember(const std::string& path, RGBController* controller)
    {
        std::lock_guard<std::mutex> lock(mutex);

        if(controller != NULL)
        {
            controllers[path] = controller;
        }
        else
        {
            without_rgb.insert(path);
        }
    }

    void Forget()
    {
        std::lock_guard<std::mutex> lock(mutex);

        controllers.clear();
        without_rgb.clear();
    }

private:
    std::thread                             thread;
    std::mutex                              mutex;
    std::condition_variable                 wake;
    bool                                    running = false;
    std::map<std::string, RGBController*>   controllers;    /* by hidraw path, the ones registered here */
    std::set<std::string>                   without_rgb;    /* asked already: no RGB                    */

    void Run()
    {
        while(true)
        {
            {
                std::unique_lock<std::mutex> lock(mutex);

                wake.wait_for(lock, std::chrono::seconds(LOGITECH_BLUETOOTH_WATCH_SECONDS), [this]{ return !running; });

                if(!running)
                {
                    break;
                }
            }

            /*---------------------------------------------*\
            | A detection run rebuilds the list itself      |
            \*---------------------------------------------*/
            if(DetectionManager::get()->GetDetectionInProgress())
            {
                continue;
            }

            Sync();
        }
    }

    void Sync()
    {
        DetectionManager*                       detection_manager   = DetectionManager::get();
        std::vector<LogitechBluetoothDevice>    devices             = ListLogitechBluetoothDevices();
        std::set<std::string>                   paths;

        for(const LogitechBluetoothDevice& device : devices)
        {
            paths.insert(device.path);
        }

        /*---------------------------------------------*\
        | Gone: disconnected, asleep, or on its cable   |
        \*---------------------------------------------*/
        std::vector<RGBController*> gone;
        {
            std::lock_guard<std::mutex> lock(mutex);

            for(auto it = controllers.begin(); it != controllers.end();)
            {
                if(paths.count(it->first) == 0)
                {
                    gone.push_back(it->second);
                    it = controllers.erase(it);
                }
                else
                {
                    it++;
                }
            }

            for(auto it = without_rgb.begin(); it != without_rgb.end();)
            {
                it = paths.count(*it) == 0 ? without_rgb.erase(it) : std::next(it);
            }
        }

        for(RGBController* controller : gone)
        {
            /*-----------------------------------------*\
            | Only when it is still registered (a       |
            | detection run since may have dropped it)  |
            \*-----------------------------------------*/
            bool registered = false;

            detection_manager->LockRGBControllers();
            for(RGBController* rgb_controller : detection_manager->GetRGBControllers())
            {
                if(rgb_controller == controller)
                {
                    registered = true;
                }
            }
            detection_manager->UnlockRGBControllers();

            if(registered)
            {
                LOG_INFO("[Logitech Bluetooth] %s disconnected", controller->GetName().c_str());
                detection_manager->UnregisterRGBController(controller);
                delete controller;
            }
        }

        /*---------------------------------------------*\
        | New: asked once whether it has RGB            |
        \*---------------------------------------------*/
        for(const LogitechBluetoothDevice& device : devices)
        {
            {
                std::lock_guard<std::mutex> lock(mutex);

                if(controllers.count(device.path) > 0 || without_rgb.count(device.path) > 0)
                {
                    continue;
                }
            }

            RGBController* controller = CreateLogitechBluetoothController(device);

            Remember(device.path, controller);

            if(controller != NULL)
            {
                detection_manager->RegisterRGBController(controller);
            }
        }
    }
};

static LogitechBluetoothWatcher watcher;

/******************************************************************************************\
*                                                                                          *
*   DetectLogitechBluetoothControllers                                                     *
*                                                                                          *
*       The Logitech devices with RGB connected over Bluetooth now; starts the watcher     *
*       for later ones                                                                     *
*                                                                                          *
\******************************************************************************************/

DetectedControllers DetectLogitechBluetoothControllers()
{
    DetectedControllers detected_controllers;

    /*-----------------------------------------------------*\
    | A detection run deletes the controllers it made       |
    | before; the watcher starts over with this run's       |
    \*-----------------------------------------------------*/
    watcher.Forget();

    for(const LogitechBluetoothDevice& device : ListLogitechBluetoothDevices())
    {
        RGBController* controller = CreateLogitechBluetoothController(device);

        watcher.Remember(device.path, controller);

        if(controller != NULL)
        {
            detected_controllers.push_back(controller);
        }
    }

    watcher.Start();

    return(detected_controllers);
}

REGISTER_DETECTOR("Logitech Bluetooth", DetectLogitechBluetoothControllers);
