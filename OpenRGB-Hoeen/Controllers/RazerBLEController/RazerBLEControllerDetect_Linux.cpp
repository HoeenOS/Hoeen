/*---------------------------------------------------------*\
| RazerBLEControllerDetect_Linux.cpp                        |
|                                                           |
|   Detector for Razer devices connected over Bluetooth LE  |
|                                                           |
|   Bluetooth devices come and go (sleep, switched to their |
|   cable or 2.4 GHz mode), and OpenRGB's hotplug only sees |
|   HID devices, so a watcher keeps their controllers in    |
|   step with BlueZ: added when one connects, removed when  |
|   it disconnects.                                         |
|                                                           |
|   This file is part of the OpenRGB project                |
|   SPDX-License-Identifier: GPL-2.0-or-later               |
\*---------------------------------------------------------*/

#include <atomic>
#include <condition_variable>
#include <mutex>
#include <thread>
#include <systemd/sd-bus.h>
#include "DetectionManager.h"
#include "LogManager.h"
#include "RazerBLEController_Linux.h"
#include "RGBController_RazerBLE_Linux.h"

#define RAZER_BLE_WATCH_SECONDS     3

static RGBController* create_controller(const RazerBLEDeviceInfo& info)
{
    return(new RGBController_RazerBLE(new RazerBLEController(info)));
}

class RazerBLEWatcher
{
public:
    ~RazerBLEWatcher()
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
            thread  = std::thread(&RazerBLEWatcher::Run, this);
        }
    }

private:
    std::thread             thread;
    std::mutex              mutex;
    std::condition_variable wake;
    bool                    running = false;

    void Run()
    {
        sd_bus* bus = NULL;

        if(sd_bus_open_system(&bus) < 0)
        {
            LOG_ERROR("[Razer Bluetooth] Could not connect to the system bus");
            return;
        }

        while(true)
        {
            {
                std::unique_lock<std::mutex> lock(mutex);

                wake.wait_for(lock, std::chrono::seconds(RAZER_BLE_WATCH_SECONDS), [this]{ return !running; });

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

            Sync(bus);
        }

        sd_bus_flush_close_unref(bus);
    }

    void Sync(sd_bus* bus)
    {
        DetectionManager*               detection_manager   = DetectionManager::get();
        std::vector<RazerBLEDeviceInfo> devices             = RazerBLEListDevices(bus);
        std::vector<RGBController*>     present;

        detection_manager->LockRGBControllers();
        for(RGBController* rgb_controller : detection_manager->GetRGBControllers())
        {
            if(dynamic_cast<RGBController_RazerBLE*>(rgb_controller) != NULL)
            {
                present.push_back(rgb_controller);
            }
        }
        detection_manager->UnlockRGBControllers();

        /*---------------------------------------------*        | Controllers know their device by its address  |
        | (the serial)                                  |
        \*---------------------------------------------*/
        for(RGBController* rgb_controller : present)
        {
            bool connected = false;

            for(const RazerBLEDeviceInfo& info : devices)
            {
                if(info.connected && rgb_controller->GetSerial() == info.address)
                {
                    connected = true;
                }
            }

            if(!connected)
            {
                LOG_INFO("[Razer Bluetooth] %s disconnected", rgb_controller->GetName().c_str());
                detection_manager->UnregisterRGBController(rgb_controller);
                delete rgb_controller;
            }
        }

        for(const RazerBLEDeviceInfo& info : devices)
        {
            bool known = false;

            for(RGBController* rgb_controller : present)
            {
                if(rgb_controller->GetSerial() == info.address)
                {
                    known = true;
                }
            }

            if(info.connected && !known)
            {
                LOG_INFO("[Razer Bluetooth] %s connected", info.name.c_str());
                detection_manager->RegisterRGBController(create_controller(info));
            }
        }
    }
};

static RazerBLEWatcher watcher;

/******************************************************************************************\
*                                                                                          *
*   DetectRazerBLEControllers                                                              *
*                                                                                          *
*       The Razer devices connected over Bluetooth now; starts the watcher for later ones  *
*                                                                                          *
\******************************************************************************************/

DetectedControllers DetectRazerBLEControllers()
{
    DetectedControllers detected_controllers;
    sd_bus*             bus = NULL;

    watcher.Start();

    if(sd_bus_open_system(&bus) < 0)
    {
        return(detected_controllers);
    }

    for(const RazerBLEDeviceInfo& info : RazerBLEListDevices(bus))
    {
        if(info.connected)
        {
            detected_controllers.push_back(create_controller(info));
        }
    }

    sd_bus_flush_close_unref(bus);

    return(detected_controllers);
}

REGISTER_DETECTOR("Razer Bluetooth", DetectRazerBLEControllers);
