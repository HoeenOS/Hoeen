/*---------------------------------------------------------*\
| RazerBLEController_Linux.cpp                              |
|                                                           |
|   Driver for Razer devices connected over Bluetooth LE,   |
|   through BlueZ (sd-bus)                                  |
|                                                           |
|   This file is part of the OpenRGB project                |
|   SPDX-License-Identifier: GPL-2.0-or-later               |
\*---------------------------------------------------------*/

#include <chrono>
#include <cstring>
#include <fcntl.h>
#include <poll.h>
#include <unistd.h>
#include <systemd/sd-bus.h>
#include "LogManager.h"
#include "RazerBLEController_Linux.h"

#define RAZER_BLE_CHUNK_SIZE        20
#define RAZER_BLE_ANSWER_MSEC       1000
#define RAZER_BLE_CALL_USEC         (3 * 1000 * 1000)

#define RAZER_BLE_STATUS_OK         0x02

/*---------------------------------------------------------*\
| Product names; other devices are named after what they    |
| call themselves                                           |
\*---------------------------------------------------------*/
static const struct
{
    unsigned short  product_id;
    const char*     name;
} razer_ble_names[] =
{
    { 0x0291,   "Razer DeathStalker V2 Pro"         },
    { 0x00A9,   "Razer Naga V2 Pro"                 },
    { 0x00AC,   "Razer Basilisk V3 Pro"             },
    { 0x00BA,   "Razer Basilisk V3 X HyperSpeed"    },
};

/*---------------------------------------------------------*\
| Reading BlueZ' object list                                |
\*---------------------------------------------------------*/
static bool read_variant_string(sd_bus_message* m, std::string& value)
{
    char        type;
    const char* contents;

    if(sd_bus_message_peek_type(m, &type, &contents) < 0)
    {
        return false;
    }

    if(type != SD_BUS_TYPE_VARIANT || contents == NULL || (strcmp(contents, "s") != 0 && strcmp(contents, "o") != 0))
    {
        return sd_bus_message_skip(m, "v") >= 0;
    }

    const char* text;

    if(sd_bus_message_read(m, "v", contents, &text) < 0)
    {
        return false;
    }

    value = text;
    return true;
}

static bool read_variant_bool(sd_bus_message* m, bool& value)
{
    char        type;
    const char* contents;

    if(sd_bus_message_peek_type(m, &type, &contents) < 0)
    {
        return false;
    }

    if(type != SD_BUS_TYPE_VARIANT || contents == NULL || strcmp(contents, "b") != 0)
    {
        return sd_bus_message_skip(m, "v") >= 0;
    }

    int flag;

    if(sd_bus_message_read(m, "v", "b", &flag) < 0)
    {
        return false;
    }

    value = flag;
    return true;
}

static bool read_variant_strv(sd_bus_message* m, std::vector<std::string>& value)
{
    char        type;
    const char* contents;

    if(sd_bus_message_peek_type(m, &type, &contents) < 0)
    {
        return false;
    }

    if(type != SD_BUS_TYPE_VARIANT || contents == NULL || strcmp(contents, "as") != 0)
    {
        return sd_bus_message_skip(m, "v") >= 0;
    }

    char** strv = NULL;

    if(sd_bus_message_enter_container(m, SD_BUS_TYPE_VARIANT, "as") < 0 || sd_bus_message_read_strv(m, &strv) < 0)
    {
        return false;
    }

    for(char** s = strv; s != NULL && *s != NULL; s++)
    {
        value.push_back(*s);
        free(*s);
    }
    free(strv);

    return sd_bus_message_exit_container(m) >= 0;
}

struct razer_ble_object
{
    std::string                 path;
    bool                        is_device           = false;
    bool                        is_characteristic   = false;
    std::string                 address;
    std::string                 name;
    std::string                 alias;
    std::string                 icon;
    std::string                 modalias;
    std::string                 uuid;
    std::vector<std::string>    uuids;
    bool                        paired              = false;
    bool                        connected           = false;
    bool                        services_resolved   = false;
};

static bool read_properties(sd_bus_message* m, razer_ble_object& object, bool device)
{
    if(sd_bus_message_enter_container(m, SD_BUS_TYPE_ARRAY, "{sv}") < 0)
    {
        return false;
    }

    int r;

    while((r = sd_bus_message_enter_container(m, SD_BUS_TYPE_DICT_ENTRY, "sv")) > 0)
    {
        const char* property;
        bool        ok;

        if(sd_bus_message_read(m, "s", &property) < 0)
        {
            return false;
        }

        if(device && strcmp(property, "Address") == 0)
            ok = read_variant_string(m, object.address);
        else if(device && strcmp(property, "Name") == 0)
            ok = read_variant_string(m, object.name);
        else if(device && strcmp(property, "Alias") == 0)
            ok = read_variant_string(m, object.alias);
        else if(device && strcmp(property, "Icon") == 0)
            ok = read_variant_string(m, object.icon);
        else if(device && strcmp(property, "Modalias") == 0)
            ok = read_variant_string(m, object.modalias);
        else if(device && strcmp(property, "UUIDs") == 0)
            ok = read_variant_strv(m, object.uuids);
        else if(device && strcmp(property, "Paired") == 0)
            ok = read_variant_bool(m, object.paired);
        else if(device && strcmp(property, "Connected") == 0)
            ok = read_variant_bool(m, object.connected);
        else if(device && strcmp(property, "ServicesResolved") == 0)
            ok = read_variant_bool(m, object.services_resolved);
        else if(!device && strcmp(property, "UUID") == 0)
            ok = read_variant_string(m, object.uuid);
        else
            ok = sd_bus_message_skip(m, "v") >= 0;

        if(!ok || sd_bus_message_exit_container(m) < 0)
        {
            return false;
        }
    }

    return r >= 0 && sd_bus_message_exit_container(m) >= 0;
}

static bool read_objects(sd_bus_message* m, std::vector<razer_ble_object>& objects)
{
    int r;

    if(sd_bus_message_enter_container(m, SD_BUS_TYPE_ARRAY, "{oa{sa{sv}}}") < 0)
    {
        return false;
    }

    while((r = sd_bus_message_enter_container(m, SD_BUS_TYPE_DICT_ENTRY, "oa{sa{sv}}")) > 0)
    {
        razer_ble_object    object;
        const char*         path;

        if(sd_bus_message_read(m, "o", &path) < 0 || sd_bus_message_enter_container(m, SD_BUS_TYPE_ARRAY, "{sa{sv}}") < 0)
        {
            return false;
        }

        object.path = path;

        while((r = sd_bus_message_enter_container(m, SD_BUS_TYPE_DICT_ENTRY, "sa{sv}")) > 0)
        {
            const char* interface;

            if(sd_bus_message_read(m, "s", &interface) < 0)
            {
                return false;
            }

            if(strcmp(interface, "org.bluez.Device1") == 0)
            {
                object.is_device = true;
                if(!read_properties(m, object, true))
                {
                    return false;
                }
            }
            else if(strcmp(interface, "org.bluez.GattCharacteristic1") == 0)
            {
                object.is_characteristic = true;
                if(!read_properties(m, object, false))
                {
                    return false;
                }
            }
            else if(sd_bus_message_skip(m, "a{sv}") < 0)
            {
                return false;
            }

            if(sd_bus_message_exit_container(m) < 0)
            {
                return false;
            }
        }

        if(r < 0 || sd_bus_message_exit_container(m) < 0 || sd_bus_message_exit_container(m) < 0)
        {
            return false;
        }

        if(object.is_device || object.is_characteristic)
        {
            objects.push_back(object);
        }
    }

    return r >= 0;
}

/*---------------------------------------------------------*\
| The Razer devices paired with this computer, connected or |
| not                                                       |
\*---------------------------------------------------------*/
std::vector<RazerBLEDeviceInfo> RazerBLEListDevices(sd_bus* bus)
{
    std::vector<RazerBLEDeviceInfo> devices;
    std::vector<razer_ble_object>   objects;
    sd_bus_error                    error   = SD_BUS_ERROR_NULL;
    sd_bus_message*                 call    = NULL;
    sd_bus_message*                 reply   = NULL;

    if(sd_bus_message_new_method_call(bus, &call, "org.bluez", "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects") < 0)
    {
        return devices;
    }

    /*-----------------------------------------------------*\
    | Without starting BlueZ: on a computer without         |
    | Bluetooth its service doesn't run, and the watcher    |
    | asking every 3 seconds made systemd try to start it   |
    | each time, a journal line each ("skipped, unmet       |
    | condition"), about 1 GB written to the disk a day.    |
    | Where BlueZ runs, nothing changes.                    |
    \*-----------------------------------------------------*/
    sd_bus_message_set_auto_start(call, 0);

    int called = sd_bus_call(bus, call, 0, &error, &reply);
    sd_bus_message_unref(call);

    if(called < 0)
    {
        sd_bus_error_free(&error);
        return devices;
    }

    bool complete = read_objects(reply, objects);
    sd_bus_message_unref(reply);

    if(!complete)
    {
        LOG_WARNING("[Razer Bluetooth] Could not read BlueZ' device list");
        return devices;
    }

    for(const razer_ble_object& object : objects)
    {
        if(!object.is_device || !object.paired)
        {
            continue;
        }

        unsigned int vendor_id  = 0;
        unsigned int product_id = 0;
        bool         razer      = false;

        if(sscanf(object.modalias.c_str(), "usb:v%4xp%4x", &vendor_id, &product_id) == 2 && vendor_id == RAZER_BLE_VENDOR_ID)
        {
            razer = true;
        }

        for(const std::string& uuid : object.uuids)
        {
            if(strcasecmp(uuid.c_str(), RAZER_BLE_SERVICE_UUID) == 0)
            {
                razer = true;
            }
        }

        if(!razer)
        {
            continue;
        }

        RazerBLEDeviceInfo info;

        info.path       = object.path;
        info.address    = object.address;
        info.name       = object.name.empty() ? object.alias : object.name;
        info.icon       = object.icon;
        info.product_id = (unsigned short)product_id;

        for(const razer_ble_object& characteristic : objects)
        {
            if(!characteristic.is_characteristic || characteristic.path.compare(0, object.path.size() + 1, object.path + "/") != 0)
            {
                continue;
            }

            if(strcasecmp(characteristic.uuid.c_str(), RAZER_BLE_WRITE_UUID) == 0)
            {
                info.write_path = characteristic.path;
            }
            else if(strcasecmp(characteristic.uuid.c_str(), RAZER_BLE_NOTIFY_UUID) == 0)
            {
                info.notify_path = characteristic.path;
            }
        }

        info.connected  = object.connected && object.services_resolved && !info.write_path.empty();

        devices.push_back(info);
    }

    return devices;
}

/*---------------------------------------------------------*\
| RazerBLEController                                        |
\*---------------------------------------------------------*/
RazerBLEController::RazerBLEController(const RazerBLEDeviceInfo& device_info)
{
    info        = device_info;
    bus         = NULL;
    notify_fd   = -1;
    request_id  = 0x30;

    if(sd_bus_open_system(&bus) < 0)
    {
        LOG_ERROR("[Razer Bluetooth] Could not connect to the system bus");
        bus = NULL;
        return;
    }

    AcquireNotify();
}

RazerBLEController::~RazerBLEController()
{
    if(notify_fd >= 0)
    {
        close(notify_fd);
    }

    if(bus != NULL)
    {
        sd_bus_flush_close_unref(bus);
    }
}

std::string RazerBLEController::GetAddress()
{
    return(info.address);
}

std::string RazerBLEController::GetName()
{
    std::string name;

    for(const auto& known : razer_ble_names)
    {
        if(known.product_id == info.product_id)
        {
            name = known.name;
        }
    }

    if(name.empty())
    {
        name = info.name.compare(0, 6, "Razer ") == 0 ? info.name : "Razer " + info.name;
    }

    return(name + " (Bluetooth)");
}

std::string RazerBLEController::GetPath()
{
    return(info.path);
}

device_type RazerBLEController::GetDeviceType()
{
    if(info.icon == "input-keyboard")
    {
        return(DEVICE_TYPE_KEYBOARD);
    }
    if(info.icon == "input-mouse")
    {
        return(DEVICE_TYPE_MOUSE);
    }
    if(info.icon == "audio-headset" || info.icon == "audio-headphones")
    {
        return(DEVICE_TYPE_HEADSET);
    }
    if(info.icon == "input-gaming")
    {
        return(DEVICE_TYPE_GAMEPAD);
    }

    return(DEVICE_TYPE_ACCESSORY);
}

/*---------------------------------------------------------*\
| The lit parts of the device (LED ids as in the USB        |
| protocol: 0x05 the keyboard's backlight, 0x01 a mouse's   |
| scroll wheel, 0x04 its logo ...)                          |
\*---------------------------------------------------------*/
std::vector<unsigned char> RazerBLEController::GetLEDIDs()
{
    std::vector<unsigned char> led_ids;

    if(!Exchange(0x10, 0x80, 0x00, 0x01, NULL, 0, &led_ids) || led_ids.empty())
    {
        led_ids.clear();
        led_ids.push_back(GetDeviceType() == DEVICE_TYPE_MOUSE ? 0x04 : 0x05);
    }

    return(led_ids);
}

bool RazerBLEController::GetEffect(unsigned char led_id, unsigned char* effect)
{
    std::vector<unsigned char> payload;

    if(!Exchange(0x10, 0x83, RAZER_BLE_BANK_SHOWN, led_id, NULL, 0, &payload) || payload.size() < 4)
    {
        return(false);
    }

    memset(effect, 0, RAZER_BLE_EFFECT_SIZE);
    memcpy(effect, payload.data(), std::min(payload.size(), (size_t)RAZER_BLE_EFFECT_SIZE));
    return(true);
}

bool RazerBLEController::GetBrightness(unsigned char led_id, unsigned char* brightness)
{
    std::vector<unsigned char> payload;

    if(!Exchange(0x10, 0x85, RAZER_BLE_BANK_SHOWN, led_id, NULL, 0, &payload) || payload.empty())
    {
        return(false);
    }

    *brightness = payload[0];
    return(true);
}

bool RazerBLEController::SetEffect(unsigned char led_id, const unsigned char* effect)
{
    bool shown = Exchange(0x10, 0x03, RAZER_BLE_BANK_SHOWN, led_id, effect, RAZER_BLE_EFFECT_SIZE, NULL);
    bool other = Exchange(0x10, 0x03, RAZER_BLE_BANK_OTHER, led_id, effect, RAZER_BLE_EFFECT_SIZE, NULL);

    return(shown || other);
}

bool RazerBLEController::SetBrightness(unsigned char led_id, unsigned char brightness)
{
    bool shown = Exchange(0x10, 0x05, RAZER_BLE_BANK_SHOWN, led_id, &brightness, 1, NULL);
    bool other = Exchange(0x10, 0x05, RAZER_BLE_BANK_OTHER, led_id, &brightness, 1, NULL);

    return(shown || other);
}

/*---------------------------------------------------------*\
| Answers arrive as notifications on a socket from BlueZ    |
| (AcquireNotify), so no D-Bus main loop is needed. Without |
| it settings are still written, just not confirmed.        |
\*---------------------------------------------------------*/
void RazerBLEController::AcquireNotify()
{
    sd_bus_error    error   = SD_BUS_ERROR_NULL;
    sd_bus_message* reply   = NULL;
    int             fd;
    uint16_t        mtu;

    if(bus == NULL || info.notify_path.empty())
    {
        return;
    }

    if(sd_bus_call_method(bus, "org.bluez", info.notify_path.c_str(), "org.bluez.GattCharacteristic1", "AcquireNotify", &error, &reply, "a{sv}", 0) < 0)
    {
        LOG_WARNING("[Razer Bluetooth] %s: no answers from the device (%s)", info.address.c_str(), error.message);
        sd_bus_error_free(&error);
        return;
    }

    if(sd_bus_message_read(reply, "hq", &fd, &mtu) >= 0)
    {
        notify_fd = fcntl(fd, F_DUPFD_CLOEXEC, 3);
    }

    sd_bus_message_unref(reply);
}

void RazerBLEController::DrainNotifications()
{
    unsigned char frame[512];

    while(notify_fd >= 0)
    {
        struct pollfd pfd = { notify_fd, POLLIN, 0 };

        if(poll(&pfd, 1, 0) <= 0 || !(pfd.revents & POLLIN) || read(notify_fd, frame, sizeof(frame)) <= 0)
        {
            break;
        }
    }
}

bool RazerBLEController::WriteValue(const unsigned char* data, size_t length)
{
    sd_bus_error    error   = SD_BUS_ERROR_NULL;
    sd_bus_message* call    = NULL;
    sd_bus_message* reply   = NULL;
    int             r;

    r = sd_bus_message_new_method_call(bus, &call, "org.bluez", info.write_path.c_str(), "org.bluez.GattCharacteristic1", "WriteValue");

    if(r >= 0)
    {
        r = sd_bus_message_append_array(call, 'y', data, length);
    }

    if(r >= 0)
    {
        r = sd_bus_message_append(call, "a{sv}", 1, "type", "s", "request");
    }

    if(r >= 0)
    {
        r = sd_bus_call(bus, call, RAZER_BLE_CALL_USEC, &error, &reply);
    }

    if(r < 0)
    {
        LOG_WARNING("[Razer Bluetooth] %s: write failed (%s)", info.address.c_str(), error.message ? error.message : strerror(-r));
    }

    sd_bus_error_free(&error);
    sd_bus_message_unref(reply);
    sd_bus_message_unref(call);

    return(r >= 0);
}

bool RazerBLEController::Exchange(unsigned char c0, unsigned char c1, unsigned char c2, unsigned char c3, const unsigned char* payload, unsigned char payload_length, std::vector<unsigned char>* response)
{
    std::lock_guard<std::mutex> lock(mutex);

    if(bus == NULL || info.write_path.empty())
    {
        return(false);
    }

    unsigned char request   = request_id++;
    unsigned char header[8] = { request, payload_length, 0x00, 0x00, c0, c1, c2, c3 };

    DrainNotifications();

    if(!WriteValue(header, sizeof(header)))
    {
        return(false);
    }

    for(unsigned int offset = 0; offset < payload_length; offset += RAZER_BLE_CHUNK_SIZE)
    {
        if(!WriteValue(payload + offset, std::min<unsigned int>(RAZER_BLE_CHUNK_SIZE, payload_length - offset)))
        {
            return(false);
        }
    }

    if(notify_fd < 0)
    {
        return(response == NULL);
    }

    /*-----------------------------------------------------*\
    | Wait for the answer header, then for its payload in   |
    | the frames after it                                   |
    \*-----------------------------------------------------*/
    std::chrono::steady_clock::time_point   deadline        = std::chrono::steady_clock::now() + std::chrono::milliseconds(RAZER_BLE_ANSWER_MSEC);
    bool                                    have_header     = false;
    unsigned int                            answer_length   = 0;
    std::vector<unsigned char>              header_rest;
    std::vector<unsigned char>              data;

    while(true)
    {
        int remaining = (int)std::chrono::duration_cast<std::chrono::milliseconds>(deadline - std::chrono::steady_clock::now()).count();

        if(remaining <= 0)
        {
            break;
        }

        struct pollfd pfd = { notify_fd, POLLIN, 0 };

        if(poll(&pfd, 1, remaining) <= 0)
        {
            break;
        }

        if(pfd.revents & (POLLHUP | POLLERR))
        {
            close(notify_fd);
            notify_fd = -1;
            return(false);
        }

        unsigned char   frame[512];
        ssize_t         size = read(notify_fd, frame, sizeof(frame));

        if(size <= 0)
        {
            continue;
        }

        if(!have_header)
        {
            if(size < 8 || frame[0] != request)
            {
                continue;
            }

            if(frame[7] != RAZER_BLE_STATUS_OK)
            {
                LOG_DEBUG("[Razer Bluetooth] %s: %02X %02X %02X %02X refused (status %02X)", info.address.c_str(), c0, c1, c2, c3, frame[7]);
                return(false);
            }

            have_header     = true;
            answer_length   = frame[1];
            header_rest.assign(frame + 8, frame + size);

            if(answer_length == 0 || response == NULL)
            {
                break;
            }

            continue;
        }

        data.insert(data.end(), frame, frame + size);

        if(data.size() >= answer_length)
        {
            break;
        }
    }

    if(!have_header)
    {
        return(false);
    }

    if(response != NULL)
    {
        if(data.size() < answer_length)
        {
            data = header_rest;
        }

        if(data.size() < answer_length)
        {
            return(false);
        }

        data.resize(answer_length);
        *response = data;
    }

    return(true);
}
