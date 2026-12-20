#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
tmp=$(mktemp -d);trap 'rm -f "$tmp"/{settings_store.h,menu.hpp,navigation.cpp,navigation,gate};rmdir "$tmp"' EXIT
cp headless/emuhub_quick_menu.hpp "$tmp/menu.hpp"
cp tools/emuhub-navigation-test.cpp "$tmp/navigation.cpp"
g++ -std=c++20 tools/emuhub-options-test.cpp -o "$tmp/gate"
"$tmp/gate"
echo "PASS Options and Touchpad timing"
cd "$tmp"
cat >settings_store.h <<'EOF'
#include <atomic>
#include <array>
#include <cstdint>
#include <algorithm>
namespace Eden {
struct GameSettings{int mute=-1,vibration=-1,resolution=-1,upscaling_filter=-1,other=42;};
std::atomic<uint64_t> session_title{1259};
GameSettings saved;
int writes=0;
bool fail=false;
GameSettings LoadGameSettings(uint64_t){return saved;}
bool SaveGameSettings(uint64_t t,GameSettings s){if(fail||t!=1259)return false;++writes;saved=s;return true;}
int kResolutionKeys[7],kUpscalingFilterKeys[5];
using ButtonMapping=std::array<unsigned,4>;
enum{game_a,game_b,game_x,game_y};
enum{pad_cross=1,pad_square=3};
}
EOF
g++ -std=c++20 -I"$root/headless" navigation.cpp -o navigation
./navigation
