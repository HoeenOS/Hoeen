/*---------------------------------------------------------*\
| RazerBLEController_Linux.h                                |
|                                                           |
|   Driver for Razer devices connected over Bluetooth LE,   |
|   through BlueZ (sd-bus)                                  |
|                                                           |
|   The devices take their settings through a vendor GATT   |
|   service. Requests are an 8 byte header (request id,     |
|   payload length, 2 reserved, 4 byte key) and the payload |
|   in 20 byte writes; answers come as notifications: a     |
|   header (request id, payload length, status in byte 7)   |
|   and the payload. Lighting payloads are the arguments of |
|   the USB protocol's extended matrix effect (class 0x0F,  |
|   id 0x02) from the effect byte on.                       |
|   Protocol notes: github.com/gh123man/opensnek            |
|   (docs/protocol/BLE_PROTOCOL.md)                         |
|                                                           |
|   This file is part of the OpenRGB project                |
|   SPDX-License-Identifier: GPL-2.0-or-later               |
\*---------------------------------------------------------*/

#pragma once

#include <mutex>
#include <string>
#include <vector>
#include "RGBController.h"

struct sd_bus;

#define RAZER_BLE_VENDOR_ID                 0x068E      /* Razer's Bluetooth SIG id */
#define RAZER_BLE_SERVICE_UUID              "52401523-f97c-7f90-0e7f-6c6f4e36db1c"
#define RAZER_BLE_WRITE_UUID                "52401524-f97c-7f90-0e7f-6c6f4e36db1c"
#define RAZER_BLE_NOTIFY_UUID               "52401525-f97c-7f90-0e7f-6c6f4e36db1c"

#define RAZER_BLE_EFFECT_SIZE               10

enum
{
    RAZER_BLE_EFFECT_NONE                   = 0x00,
    RAZER_BLE_EFFECT_STATIC                 = 0x01,
    RAZER_BLE_EFFECT_BREATHING              = 0x02,
    RAZER_BLE_EFFECT_SPECTRUM_CYCLE         = 0x03,
    RAZER_BLE_EFFECT_WAVE                   = 0x04,
    RAZER_BLE_EFFECT_REACTIVE               = 0x05,
};

/*---------------------------------------------------------*\
| Lighting settings are kept in banks (key byte 2), and     |
| devices show different ones: the DeathStalker V2 Pro      |
| shows bank 0x01, the BlackWidow V3 Mini bank 0x00 (other  |
| banks hold profiles). Settings go to both.                |
\*---------------------------------------------------------*/
#define RAZER_BLE_BANK_SHOWN                0x01
#define RAZER_BLE_BANK_OTHER                0x00

/*---------------------------------------------------------*\
| A Razer device paired over Bluetooth, as BlueZ lists it   |
\*---------------------------------------------------------*/
struct RazerBLEDeviceInfo
{
    std::string     path;           /* BlueZ object, /org/bluez/hci0/dev_...    */
    std::string     address;
    std::string     name;
    std::string     icon;
    unsigned short  product_id;
    bool            connected;      /* connected, services resolved             */
    std::string     write_path;     /* vendor characteristics                   */
    std::string     notify_path;
};

std::vector<RazerBLEDeviceInfo> RazerBLEListDevices(sd_bus* bus);

class RazerBLEController
{
public:
    RazerBLEController(const RazerBLEDeviceInfo& info);
    ~RazerBLEController();

    std::string                 GetAddress();
    std::string                 GetName();
    std::string                 GetPath();
    device_type                 GetDeviceType();

    std::vector<unsigned char>  GetLEDIDs();
    bool                        GetEffect(unsigned char led_id, unsigned char* effect);
    bool                        GetBrightness(unsigned char led_id, unsigned char* brightness);

    bool                        SetEffect(unsigned char led_id, const unsigned char* effect);
    bool                        SetBrightness(unsigned char led_id, unsigned char brightness);

private:
    RazerBLEDeviceInfo          info;
    sd_bus*                     bus;
    int                         notify_fd;
    unsigned char               request_id;
    std::mutex                  mutex;

    void                        AcquireNotify();
    void                        DrainNotifications();
    bool                        Exchange(unsigned char c0, unsigned char c1, unsigned char c2, unsigned char c3,
                                         const unsigned char* payload, unsigned char payload_length,
                                         std::vector<unsigned char>* response);
    bool                        WriteValue(const unsigned char* data, size_t length);
};
