// ProsperoEden - Launcher: a game's own settings by category (Library > Game settings > Video,
// Performance, Audio, Controls, System, Language) and the button mapping (Settings > Controls,
// or a game's own).
// Copyright (C) 2026 BlackBearReloaded
// SPDX-License-Identifier: GPL-3.0-or-later
// Launcher option model extracted from game_options.cpp 071749a65062e0714f044f5c2d62824f3d3450f22e99db60e6bc1ea80930a6bd
#define EH_PROSPERO 1
#pragma once
#include "settings_store.h"
#include <vector>
#include <string>
#include <algorithm>
namespace Eden::Quick::Native {
inline const char* tr(const char* s){return s;}
inline constexpr const char* TR(const char* s){return s;}
inline std::string fill(std::string s,std::initializer_list<std::string> v){return s.replace(s.find("{0}"),3,*v.begin());}
struct Preferences {
    int renderer=0,resolution=0,filter=0,astc=0,refresh=0,hud_size=0,hud_corner=0,post_processing=0;
    int frame_gen_method=0,frame_gen_type=0,frame_gen_target=0,frame_gen_multiplier=0,speed_limit=0,volume=100,language=0;
    bool hud=false,mute=false,vibration=true,frame_gen=false,block_list=false,async_shaders=false,fast_gpu=false,unsafe_cpu=false,unsafe_dma=false,reactive_flushing=false,skip_invalidation=false,compact_memory=false;
    ButtonMapping mapping=kDefaultMapping;
};
struct Services {
    std::vector<std::string> resolution_labels(){return {std::begin(kResolutionKeys),std::end(kResolutionKeys)};}
    std::vector<std::string> filter_labels(){return {std::begin(kUpscalingFilterKeys),std::end(kUpscalingFilterKeys)};}
    std::vector<std::string> language_labels(){return {std::begin(kLanguageKeys),std::end(kLanguageKeys)};}
    std::vector<std::string> astc_labels(){return {"Compressed","Full"};}
    std::vector<std::string> post_processing_labels(){return {};}
    int frame_gen_state(){return 0;}
    int mihawkgen_state(){return 0;}
};
inline constexpr const char *kHudCornerNames[] = {"Top left", "Top right", "Bottom left", "Bottom right"};
inline constexpr const char *kHudSizeNames[] = {"Regular", "Medium", "Large"};
inline constexpr int kSpeedLimitPercents[] = {100, 150, 200, 300, 0};
enum Category : int
{
    category_video,
    category_performance,
    category_audio,
    category_controls,
    category_system,
    category_language,
};
// The Video category's rows that say something of their own once chosen.
constexpr int kAstcRow = 3;
constexpr int kRefreshRow = 4;
constexpr int kHudRow = 5;
constexpr int kHudSizeRow = 6;
constexpr int kHudCornerRow = 7;
constexpr int kPostProcessingRow = 8;
// Frame generation follows the overlay's rows wherever it is shown (with_option): toggle, method,
// target and multiplier. The last needs no row constant (the chain falls through).
constexpr int kFrameGenRow = 9, kFrameGenMethodRow = 10, kFrameGenTargetRow = 11;
// The Controls category's rows.
constexpr int kVibrationRow = 0;
constexpr int kMappingRow = 1;
constexpr int kControllerRow = 2;
// The Performance category's row after its eight switches: the row Settings > Performance has
// there too (settings.cpp's speed_limit_row), so performance_about() describes it.
constexpr int kSpeedLimitRow = 8;
// The System category's row.
constexpr int kSeedRow = 0;

inline const char *on_off(bool value)
{
    return value ? tr("On") : tr("Off");
}

inline std::string percent(int value)
{
    return fill(tr("{0}%"), {std::to_string(value)});
}

inline std::string pick(const std::vector<std::string> &values, int index)
{
    return index >= 0 && index < static_cast<int>(values.size()) ? values[static_cast<std::size_t>(index)] :
                                                                   std::string{"-"};
}

// The speed limits as the menu writes them (settings.cpp): percentages, then Unlimited.
inline std::vector<std::string> speed_limit_names()
{
    std::vector<std::string> names;
    for (const int value : kSpeedLimitPercents)
        names.push_back(value > 0 ? percent(value) : std::string{tr("Unlimited")});
    return names;
}

// One setting of a game: its choices, the one the game has (-1: it follows Settings), and what
// Settings has.
struct Option
{
    std::string name;
    std::vector<std::string> values;
    int value = -1;
    std::string usual;
    bool locked = false; // shown greyed out: it cannot be changed now
};

inline bool *performance_switch(Preferences &prefs, int index)
{
    bool *const switches[] = {&prefs.block_list, &prefs.async_shaders,     &prefs.fast_gpu,
                              &prefs.unsafe_cpu, &prefs.unsafe_dma,        &prefs.reactive_flushing,
                              &prefs.skip_invalidation, &prefs.compact_memory};
    return switches[std::clamp(index, 0, 7)];
}

// rates: the refresh rates as the launcher writes them (Launcher::hertz).
inline std::vector<Option> options(int category, const GameSettings &game, Preferences prefs,
                            Services &services, const std::vector<std::string> &rates)
{
    const std::vector<std::string> off_on = {tr("Off"), tr("On")};
    std::vector<Option> rows;
    switch (category)
    {
    case category_video:
    {
        const std::vector<std::string> renderers = {"OpenGL", "Vulkan"};
        const auto &resolutions = services.resolution_labels();
        // A resolution's short name is how its label starts: "0.5x (faster, softer)" is "0.5x".
        const std::string usual_resolution = pick(resolutions, prefs.resolution);
        rows.push_back({tr("Renderer"), renderers, game.renderer, pick(renderers, prefs.renderer)});
        rows.push_back({tr("Resolution"), resolutions, game.resolution,
                        usual_resolution.substr(0, usual_resolution.find(' '))});
        rows.push_back({tr("Upscaling filter"), services.filter_labels(), game.upscaling_filter,
                        pick(services.filter_labels(), prefs.filter)});
        rows.push_back({tr("ASTC textures"), services.astc_labels(), game.astc_textures,
                        pick(services.astc_labels(), prefs.astc)});
        rows.push_back({tr("Refresh rate"), rates, game.refresh, pick(rates, prefs.refresh)});
        rows.push_back({tr("FPS overlay"), off_on, game.hud, on_off(prefs.hud)});
        // The overlay's chip: how large it is drawn, and which corner of the picture it stands in.
        rows.push_back({tr("Overlay size"), {tr("Regular"), tr("Medium"), tr("Large")}, game.hud_size,
                        tr(kHudSizeNames[std::clamp(prefs.hud_size, 0, 2)])});
        rows.push_back({tr("Overlay corner"), {tr("Top left"), tr("Top right"), tr("Bottom left"),
                                               tr("Bottom right")},
                        game.hud_corner, tr(kHudCornerNames[std::clamp(prefs.hud_corner, 0, 3)])});
        // One of Eden's ReShade FX presets, or off (the Vulkan renderer draws it).
        rows.push_back({tr("Post-processing"), services.post_processing_labels(), -1,
                        pick(services.post_processing_labels(), prefs.post_processing)});
        // Frame generation comes last on purpose: the rows above keep the indexes with_option()
        // and the saved game settings use. Vulkan only -- the OpenGL renderer has no frame
        // generation. Not shown in a build without either method compiled.
        if (services.frame_gen_state() == 0 && services.mihawkgen_state() == 0)
            break;
        const int method = prefs.frame_gen_method;
        const bool locked = method == 0 ? services.frame_gen_state() != 2
                                        : services.mihawkgen_state() != 2;
        rows.push_back({tr("Frame generation"), off_on, game.frame_gen, on_off(prefs.frame_gen), locked});
        const std::vector<std::string> methods = {"Lossless Scaling", "MihawkGen"};
        rows.push_back({tr("Frame gen method"), methods, game.frame_gen_method,
                        pick(methods, prefs.frame_gen_method)});
        // Indexes match the settings layer's tables (settings_store.h). Eden's two controls work the
        // way Eden defines them: a target rate makes the pacer add as many frames as that rate
        // needs, up to Eden's own maximum; "Auto" asks for none and leaves the multiplier in charge.
        const std::vector<std::string> multipliers = {"2x", "3x", "4x"};
        const auto hz = [](const char *value) { return fill(tr("{0} Hz"), {value}); };
        const std::vector<std::string> frames = {tr("Auto"), hz("60"), hz("90"), hz("120"), hz("144"),
                                                 hz("240")};
        rows.push_back({tr("Frame gen target"), frames, game.frame_gen_target,
                        pick(frames, prefs.frame_gen_target), locked});
        rows.push_back({tr("Frame gen multiplier"), multipliers, game.frame_gen_multiplier,
                        pick(multipliers, prefs.frame_gen_multiplier), locked});
        break;
    }
    case category_performance:
    {
        static constexpr const char *kNames[] = {
            TR("Compile ahead"),        TR("Asynchronous shaders"), TR("Faster GPU emulation"),
            TR("Faster CPU emulation"), TR("Faster DMA"),           TR("Reactive flushing"),
            TR("Skip CPU invalidation"), TR("Compact memory")};
        for (int i = 0; i < 8; ++i)
        {
            // Asynchronous shaders act with Vulkan only (settings.cpp).
            rows.push_back({std::string(tr(kNames[i])) + (i == 1 ? " (Vulkan)" : ""), off_on,
                            game.performance[static_cast<std::size_t>(i)],
                            on_off(*performance_switch(prefs, i))});
        }
        // How fast this game may run (kSpeedLimitRow).
        const std::vector<std::string> speeds = speed_limit_names();
        rows.push_back({tr("Speed limit"), speeds, game.speed_limit, pick(speeds, prefs.speed_limit)});
        break;
    }
    case category_audio:
    {
        std::vector<std::string> levels;
        for (int level = 0; level <= 100; level += 10)
            levels.push_back(percent(level));
        rows.push_back({tr("Game volume"), levels, game.volume < 0 ? -1 : game.volume / 10,
                        percent(prefs.volume)});
        rows.push_back({tr("Mute"), off_on, game.mute, on_off(prefs.mute)});
        break;
    }
    case category_controls:
        rows.push_back({tr("Vibration"), off_on, game.vibration, on_off(prefs.vibration)});
        rows.push_back({tr("Button mapping"), {tr("This game")}, game.own_mapping ? 0 : -1,
                        prefs.mapping == kDefaultMapping ? tr("As usual") : tr("Changed")});
        // The controller the game is given: without a choice, what it takes, a Pro Controller
        // first. Some games take one and then only work with another.
        rows.push_back({tr("Controller type"),
                        {tr("Pro Controller"), tr("Handheld"), tr("Dual Joy-Cons"), tr("Left Joy-Con"),
                         tr("Right Joy-Con")},
                        game.controller, tr("Automatic")});
        break;
    case category_system:
        // The seed is a number: the row's one choice is the game's (0 until one is typed, with
        // Cross). Without a seed the game is loaded at a new random address at every start.
        rows.push_back({tr("RNG seed"), {std::to_string(std::max<std::int64_t>(game.rng_seed, 0))},
                        game.rng_seed >= 0 ? 0 : -1, tr("Random")});
        break;
    default:
        rows.push_back({tr("Language"), services.language_labels(), game.language,
                        pick(services.language_labels(), prefs.language)});
        break;
    }
    return rows;
}

// The game's settings with one choice changed (-1: back to Settings).
inline GameSettings with_option(GameSettings game, int category, int row, int value, const Preferences &prefs)
{
    switch (category)
    {
    case category_video:
        (row == 0 ? game.renderer : row == 1 ? game.resolution : row == 2 ? game.upscaling_filter :
         row == kAstcRow ? game.astc_textures : row == kRefreshRow ? game.refresh : row == kHudRow ? game.hud :
         row == kHudSizeRow ? game.hud_size : row == kHudCornerRow ? game.hud_corner :

         row == kFrameGenRow ? game.frame_gen : row == kFrameGenMethodRow ? game.frame_gen_method :
         row == kFrameGenTargetRow ? game.frame_gen_target : game.frame_gen_multiplier) = value;
        break;
    case category_performance:
        if (row == kSpeedLimitRow)
            game.speed_limit = value;
        else
            game.performance[static_cast<std::size_t>(std::clamp(row, 0, 7))] = value;
        break;
    case category_audio:
        if (row == 0)
            game.volume = value < 0 ? -1 : value * 10;
        else
            game.mute = value;
        break;
    case category_controls:
        if (row == kVibrationRow)
            game.vibration = value;
        else if (row == kControllerRow)
            game.controller = value;
        else
        {
            // A mapping of its own starts as Settings' one.
            if (!game.own_mapping && value >= 0)
                game.mapping = prefs.mapping;
            game.own_mapping = value >= 0;
        }
        break;
    case category_system:
        game.rng_seed = value < 0 ? -1 : std::max<std::int64_t>(game.rng_seed, 0);
        break;
    default:
        game.language = value;
        break;
    }
    return game;
}


}
