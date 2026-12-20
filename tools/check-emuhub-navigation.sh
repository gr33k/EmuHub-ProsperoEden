#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
tmp=$(mktemp -d);trap 'rm -f "$tmp"/{*.h,*.hpp,*.cpp,navigation,gate};rmdir "$tmp"' EXIT
cp headless/emuhub_quick_menu.hpp "$tmp/menu.hpp"
cp tools/emuhub-navigation-test.cpp "$tmp/navigation.cpp"
g++ -std=c++20 tools/emuhub-options-test.cpp -o "$tmp/gate"
"$tmp/gate"
echo "PASS Options and Touchpad timing"
cd "$tmp"
! grep -Eq 'hud_chord|old_chord|hud_toggle = true|return_to_menu = true' "$root/headless/pad.cpp" || exit 1
cp "$root/headless/"{emuhub_native_frame.h,emuhub_native_model.h,emuhub_native_settings.h,switch_menu_view.h,ps5_switch_safe_menu.hpp} .
cp "$root/tools/emuhub-native-test.cpp" .
cat >settings_store.h <<'EOF'
#pragma once
#include <algorithm>
#include <array>
#include <atomic>
#include <cstdint>
#include <string>
namespace Eden {
using ButtonMapping=std::array<unsigned,4>;
constexpr ButtonMapping kDefaultMapping{0,1,2,3};
enum{game_a,game_b,game_x,game_y};
enum{pad_cross=1,pad_square=3};
inline constexpr const char* kResolutionKeys[]={"0.5x","0.75x","1x","1.5x","2x","3x","4x"};
inline constexpr const char* kUpscalingFilterKeys[]={"bilinear","fsr","bicubic","nearest","fsr3"};
inline constexpr const char* kLanguageKeys[]={"en-US","de","ja"};
struct GameSettings {
    int renderer=-1,resolution=-1,upscaling_filter=-1,astc_textures=-1,refresh=-1,hud_size=-1,hud_corner=-1;
    int frame_gen_method=-1,frame_gen_type=-1,frame_gen_target=-1,frame_gen_multiplier=-1,speed_limit=-1,volume=-1,language=-1,controller=-1;
    int hud=-1,mute=-1,vibration=-1,frame_gen=-1;
    int64_t rng_seed=-1;
    bool own_mapping=false;
    int other=42;
    ButtonMapping mapping=kDefaultMapping;
    std::array<int,8> performance{-1,-1,-1,-1,-1,-1,-1,-1};
};
std::atomic<uint64_t> session_title{1259};
GameSettings saved;
int writes=0;
bool fail=false;
GameSettings LoadGameSettings(uint64_t){return saved;}
bool SaveGameSettings(uint64_t t,GameSettings s){if(fail||t!=1259)return false;++writes;saved=s;return true;}
}
EOF
for unit in navigation emuhub-native-test;do
 g++ -std=c++20 -pthread "$unit.cpp" -o navigation
 ./navigation
done
