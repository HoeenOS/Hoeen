/*---------------------------------------------------------*\
| RGBController_RazerBLE_Linux.cpp                          |
|                                                           |
|   RGBController for Razer devices connected over          |
|   Bluetooth LE                                            |
|                                                           |
|   This file is part of the OpenRGB project                |
|   SPDX-License-Identifier: GPL-2.0-or-later               |
\*---------------------------------------------------------*/

#include <cstring>
#include "RGBController_RazerBLE_Linux.h"

/**------------------------------------------------------------------*\
    @name Razer Bluetooth
    @category Keyboard,Mouse
    @type Bluetooth
    @save :x:
    @direct :white_check_mark:
    @effects :white_check_mark:
    @detectors DetectRazerBLEControllers
    @comment Razer devices connected over Bluetooth LE (vendor id
        0x068E), through BlueZ. Every lit part takes one color; Direct
        sets them one by one.
\*-------------------------------------------------------------------*/

#define RAZER_BLE_MAX_BRIGHTNESS    255
#define RAZER_BLE_WAVE_SPEED        0x28

static const char* led_name(unsigned char led_id)
{
    switch(led_id)
    {
        case 0x01:  return "Scroll Wheel";
        case 0x03:  return "Battery";
        case 0x04:  return "Logo";
        case 0x05:  return "Backlight";
        case 0x0A:  return "Underglow";
        case 0x10:  return "Right Side";
        case 0x11:  return "Left Side";
        default:    return "Lighting";
    }
}

static mode make_mode(const char* name, int value, unsigned int flags, unsigned int color_mode)
{
    mode new_mode;

    new_mode.name           = name;
    new_mode.value          = value;
    new_mode.flags          = flags;
    new_mode.color_mode     = color_mode;

    if(flags & MODE_FLAG_HAS_BRIGHTNESS)
    {
        new_mode.brightness_min = 0;
        new_mode.brightness_max = RAZER_BLE_MAX_BRIGHTNESS;
        new_mode.brightness     = RAZER_BLE_MAX_BRIGHTNESS;
    }

    return(new_mode);
}

RGBController_RazerBLE::RGBController_RazerBLE(RazerBLEController* controller_ptr)
{
    controller      = controller_ptr;

    name            = controller->GetName();
    vendor          = "Razer";
    type            = controller->GetDeviceType();
    description     = "Razer Bluetooth LE Device";
    location        = "Bluetooth: " + controller->GetAddress();
    serial          = controller->GetAddress();

    mode Direct     = make_mode("Direct", RAZER_BLE_MODE_DIRECT, MODE_FLAG_HAS_PER_LED_COLOR | MODE_FLAG_HAS_BRIGHTNESS, MODE_COLORS_PER_LED);
    modes.push_back(Direct);

    mode Off        = make_mode("Off", RAZER_BLE_MODE_OFF, 0, MODE_COLORS_NONE);
    modes.push_back(Off);

    mode Static     = make_mode("Static", RAZER_BLE_MODE_STATIC, MODE_FLAG_HAS_MODE_SPECIFIC_COLOR | MODE_FLAG_HAS_BRIGHTNESS, MODE_COLORS_MODE_SPECIFIC);
    Static.colors_min = 1;
    Static.colors_max = 1;
    Static.colors.resize(1, ToRGBColor(255, 255, 255));
    modes.push_back(Static);

    mode Breathing  = make_mode("Breathing", RAZER_BLE_MODE_BREATHING, MODE_FLAG_HAS_MODE_SPECIFIC_COLOR | MODE_FLAG_HAS_RANDOM_COLOR | MODE_FLAG_HAS_BRIGHTNESS, MODE_COLORS_MODE_SPECIFIC);
    Breathing.colors_min = 1;
    Breathing.colors_max = 2;
    Breathing.colors.resize(1, ToRGBColor(255, 255, 255));
    modes.push_back(Breathing);

    mode Spectrum   = make_mode("Spectrum Cycle", RAZER_BLE_MODE_SPECTRUM_CYCLE, MODE_FLAG_HAS_BRIGHTNESS, MODE_COLORS_NONE);
    modes.push_back(Spectrum);

    mode Wave       = make_mode("Wave", RAZER_BLE_MODE_WAVE, MODE_FLAG_HAS_DIRECTION_LR | MODE_FLAG_HAS_BRIGHTNESS, MODE_COLORS_NONE);
    Wave.direction  = MODE_DIRECTION_RIGHT;
    modes.push_back(Wave);

    /*-----------------------------------------------------*\
    | The device's reactive speed is how long a key stays   |
    | lit (1 short - 4 long); faster is shorter here        |
    \*-----------------------------------------------------*/
    mode Reactive   = make_mode("Reactive", RAZER_BLE_MODE_REACTIVE, MODE_FLAG_HAS_MODE_SPECIFIC_COLOR | MODE_FLAG_HAS_SPEED | MODE_FLAG_HAS_BRIGHTNESS, MODE_COLORS_MODE_SPECIFIC);
    Reactive.speed_min  = 1;
    Reactive.speed_max  = 4;
    Reactive.speed      = 2;
    Reactive.colors_min = 1;
    Reactive.colors_max = 1;
    Reactive.colors.resize(1, ToRGBColor(255, 255, 255));
    modes.push_back(Reactive);

    led_ids = controller->GetLEDIDs();

    SetupZones();
    ReadState();
}

RGBController_RazerBLE::~RGBController_RazerBLE()
{
    Shutdown();

    delete controller;
}

void RGBController_RazerBLE::SetupZones()
{
    for(unsigned char led_id : led_ids)
    {
        zone new_zone;

        new_zone.name       = led_name(led_id);
        new_zone.type       = ZONE_TYPE_SINGLE;
        new_zone.leds_min   = 1;
        new_zone.leds_max   = 1;
        new_zone.leds_count = 1;
        zones.push_back(new_zone);

        led new_led;

        new_led.name        = new_zone.name;
        new_led.value       = led_id;
        leds.push_back(new_led);
    }

    SetupColors();
}

/*---------------------------------------------------------*\
| Start with what the device shows                          |
\*---------------------------------------------------------*/
void RGBController_RazerBLE::ReadState()
{
    unsigned char effect[RAZER_BLE_EFFECT_SIZE];
    unsigned char brightness;

    if(led_ids.empty())
    {
        return;
    }

    if(controller->GetBrightness(led_ids[0], &brightness))
    {
        for(mode& each : modes)
        {
            if(each.flags & MODE_FLAG_HAS_BRIGHTNESS)
            {
                each.brightness = brightness;
            }
        }
    }

    if(!controller->GetEffect(led_ids[0], effect))
    {
        active_mode = RAZER_BLE_MODE_STATIC;
        return;
    }

    RGBColor first  = ToRGBColor(effect[4], effect[5], effect[6]);
    RGBColor second = ToRGBColor(effect[7], effect[8], effect[9]);

    switch(effect[0])
    {
        case RAZER_BLE_EFFECT_NONE:
            active_mode = RAZER_BLE_MODE_OFF;
            break;

        case RAZER_BLE_EFFECT_BREATHING:
            active_mode = RAZER_BLE_MODE_BREATHING;
            if(effect[3] == 0)
            {
                modes[active_mode].color_mode = MODE_COLORS_RANDOM;
            }
            else
            {
                modes[active_mode].colors.assign(1, first);
                if(effect[3] >= 2)
                {
                    modes[active_mode].colors.push_back(second);
                }
            }
            break;

        case RAZER_BLE_EFFECT_SPECTRUM_CYCLE:
            active_mode = RAZER_BLE_MODE_SPECTRUM_CYCLE;
            break;

        case RAZER_BLE_EFFECT_WAVE:
            active_mode = RAZER_BLE_MODE_WAVE;
            modes[active_mode].direction = effect[1] == 2 ? MODE_DIRECTION_LEFT : MODE_DIRECTION_RIGHT;
            break;

        case RAZER_BLE_EFFECT_REACTIVE:
            active_mode = RAZER_BLE_MODE_REACTIVE;
            modes[active_mode].colors[0] = first;
            if(effect[2] >= 1 && effect[2] <= 4)
            {
                modes[active_mode].speed = 5 - effect[2];
            }
            break;

        default:
            active_mode = RAZER_BLE_MODE_STATIC;
            modes[active_mode].colors[0] = first;
            break;
    }

    for(std::size_t led_idx = 0; led_idx < colors.size(); led_idx++)
    {
        colors[led_idx] = effect[0] == RAZER_BLE_EFFECT_STATIC ? first : modes[RAZER_BLE_MODE_STATIC].colors[0];
    }
}

void RGBController_RazerBLE::ApplyLEDColor(unsigned int led_idx)
{
    unsigned char effect[RAZER_BLE_EFFECT_SIZE] = { RAZER_BLE_EFFECT_STATIC, 0x00, 0x00, 0x01 };

    effect[4] = RGBGetRValue(colors[led_idx]);
    effect[5] = RGBGetGValue(colors[led_idx]);
    effect[6] = RGBGetBValue(colors[led_idx]);

    controller->SetEffect(led_ids[led_idx], effect);
}

void RGBController_RazerBLE::DeviceUpdateMode()
{
    const mode&     active                          = modes[active_mode];
    unsigned char   effect[RAZER_BLE_EFFECT_SIZE]   = { 0 };

    if(active.flags & MODE_FLAG_HAS_BRIGHTNESS)
    {
        for(unsigned char led_id : led_ids)
        {
            controller->SetBrightness(led_id, (unsigned char)active.brightness);
        }
    }

    switch(active.value)
    {
        case RAZER_BLE_MODE_DIRECT:
            for(unsigned int led_idx = 0; led_idx < led_ids.size(); led_idx++)
            {
                ApplyLEDColor(led_idx);
            }
            return;

        case RAZER_BLE_MODE_OFF:
            effect[0] = RAZER_BLE_EFFECT_NONE;
            break;

        case RAZER_BLE_MODE_STATIC:
            effect[0] = RAZER_BLE_EFFECT_STATIC;
            effect[3] = 1;
            break;

        case RAZER_BLE_MODE_BREATHING:
            effect[0] = RAZER_BLE_EFFECT_BREATHING;
            if(active.color_mode != MODE_COLORS_RANDOM)
            {
                effect[1] = active.colors.size() >= 2 ? 2 : 1;
                effect[3] = effect[1];
            }
            break;

        case RAZER_BLE_MODE_SPECTRUM_CYCLE:
            effect[0] = RAZER_BLE_EFFECT_SPECTRUM_CYCLE;
            break;

        case RAZER_BLE_MODE_WAVE:
            effect[0] = RAZER_BLE_EFFECT_WAVE;
            effect[1] = active.direction == MODE_DIRECTION_LEFT ? 2 : 1;
            effect[2] = RAZER_BLE_WAVE_SPEED;
            break;

        case RAZER_BLE_MODE_REACTIVE:
            effect[0] = RAZER_BLE_EFFECT_REACTIVE;
            effect[2] = (unsigned char)(5 - active.speed);
            effect[3] = 1;
            break;
    }

    for(unsigned int color_idx = 0; color_idx < effect[3] && color_idx < active.colors.size() && color_idx < 2; color_idx++)
    {
        effect[4 + color_idx * 3] = RGBGetRValue(active.colors[color_idx]);
        effect[5 + color_idx * 3] = RGBGetGValue(active.colors[color_idx]);
        effect[6 + color_idx * 3] = RGBGetBValue(active.colors[color_idx]);
    }

    for(unsigned char led_id : led_ids)
    {
        controller->SetEffect(led_id, effect);
    }
}

void RGBController_RazerBLE::DeviceUpdateLEDs()
{
    for(unsigned int led_idx = 0; led_idx < led_ids.size(); led_idx++)
    {
        ApplyLEDColor(led_idx);
    }
}

void RGBController_RazerBLE::DeviceUpdateZoneLEDs(int zone)
{
    if(zone >= 0 && (unsigned int)zone < led_ids.size())
    {
        ApplyLEDColor(zone);
    }
}

void RGBController_RazerBLE::DeviceUpdateSingleLED(int led)
{
    DeviceUpdateZoneLEDs(led);
}

