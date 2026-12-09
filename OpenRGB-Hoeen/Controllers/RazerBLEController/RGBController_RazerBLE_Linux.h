/*---------------------------------------------------------*\
| RGBController_RazerBLE_Linux.h                            |
|                                                           |
|   RGBController for Razer devices connected over          |
|   Bluetooth LE                                            |
|                                                           |
|   This file is part of the OpenRGB project                |
|   SPDX-License-Identifier: GPL-2.0-or-later               |
\*---------------------------------------------------------*/

#pragma once

#include "RGBController.h"
#include "RazerBLEController_Linux.h"

enum
{
    RAZER_BLE_MODE_DIRECT,
    RAZER_BLE_MODE_OFF,
    RAZER_BLE_MODE_STATIC,
    RAZER_BLE_MODE_BREATHING,
    RAZER_BLE_MODE_SPECTRUM_CYCLE,
    RAZER_BLE_MODE_WAVE,
    RAZER_BLE_MODE_REACTIVE,
};

class RGBController_RazerBLE : public RGBController
{
public:
    RGBController_RazerBLE(RazerBLEController* controller_ptr);
    ~RGBController_RazerBLE();

    void        SetupZones();

    void        DeviceUpdateLEDs();
    void        DeviceUpdateZoneLEDs(int zone);
    void        DeviceUpdateSingleLED(int led);

    void        DeviceUpdateMode();

private:
    RazerBLEController*         controller;
    std::vector<unsigned char>  led_ids;

    void        ReadState();
    void        ApplyLEDColor(unsigned int led_idx);
};
