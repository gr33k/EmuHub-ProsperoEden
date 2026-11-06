// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <string>
#include <string_view>

namespace Eden {

struct ForwardedArgs {
    std::string rom;
    bool exit_after_game = false;
    bool exit_on_forwarded_error = false;
    bool emuhub_provider = false;
    struct Video {
        int renderer = -1;
        int resolution = -1;
        int filter = -1;
        int output = -1;
        bool specified = false;
        bool valid = true;
    } video;
};

inline ForwardedArgs::Video ParseForwardedVideo(std::string_view value) {
    ForwardedArgs::Video video;
    video.specified = true;
    constexpr std::string_view choices[][8] = {
        {"inherit", "opengl", "vulkan"},
        {"inherit", "0.5x", "0.75x", "1x", "1.5x", "2x", "3x", "4x"},
        {"inherit", "bilinear", "fsr", "bicubic", "nearest"},
        {"inherit", "1080p", "1440p", "2160p"},
    };
    int* fields[] = {&video.renderer, &video.resolution, &video.filter, &video.output};
    for (int field = 0; field < 4; ++field) {
        const auto comma = value.find(',');
        const auto part = value.substr(0, comma);
        bool found = false;
        for (int index = 0; index < 8; ++index) {
            if (!choices[field][index].empty() && choices[field][index] == part) {
                *fields[field] = index - 1;
                found = true;
                break;
            }
        }
        if (!found || (field < 3 && comma == std::string_view::npos) ||
            (field == 3 && comma != std::string_view::npos)) {
            video.valid = false;
            return video;
        }
        if (field < 3) value.remove_prefix(comma + 1);
    }
    return video;
}

inline ForwardedArgs ParseForwardedArgs(int argc, char** argv) {
    ForwardedArgs result;
    if (argc <= 0 || argv == nullptr) return result;
    constexpr std::string_view rom_flag = "--rom";
    constexpr std::string_view rom_prefix = "--rom=";
    for (int i = 0; i < argc; ++i) {
        if (argv[i] == nullptr) break;
        const std::string_view arg{argv[i]};
        if (arg == "--exit-after-game") {
            result.exit_after_game = true;
        } else if (arg == "--exit-on-forwarded-error") {
            result.exit_on_forwarded_error = true;
        } else if (arg == "--emuhub-provider") {
            result.emuhub_provider = true;
        } else if (arg.starts_with("--emuhub-video=")) {
            result.video = ParseForwardedVideo(arg.substr(sizeof("--emuhub-video=") - 1));
        } else if (arg == rom_flag) {
            if (i + 1 < argc && argv[i + 1] != nullptr) result.rom = argv[++i];
        } else if (arg.starts_with(rom_prefix)) {
            result.rom = std::string{arg.substr(rom_prefix.size())};
        }
    }
    return result;
}

inline bool ValidEmuHubProviderRequest(const ForwardedArgs& args) {
    return !args.emuhub_provider ||
           (!args.rom.empty() && args.exit_after_game && args.exit_on_forwarded_error);
}

inline std::string ResolveForwardedRom(std::string_view rom, std::string_view roms_dir) {
    while (!rom.empty() && (rom.back() == ' ' || rom.back() == '\r' || rom.back() == '\n')) rom.remove_suffix(1);
    if (rom.empty()) return {};
    if (rom.front() == '/') return std::string{rom};
    for (std::string_view rest = rom; !rest.empty();) {
        const auto slash = rest.find('/');
        if (rest.substr(0, slash) == "..") return {};
        if (slash == std::string_view::npos) break;
        rest.remove_prefix(slash + 1);
    }
    std::string path{roms_dir};
    if (!path.empty() && path.back() != '/') path += '/';
    path += rom;
    return path;
}

}
