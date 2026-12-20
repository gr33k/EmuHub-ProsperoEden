#include "menu.hpp"
#include <cassert>
#include <cstdio>
int main(){
 using namespace Eden;
 using namespace emuhub_switch_menu;
 State menu;
 Quick::Navigator nav;
 ButtonMapping m{0,1,2,3};auto original=m;
 unsigned gen=0;bool toggle=false,quit=false;
 auto input=[&](unsigned k){ nav.consume(menu,k,gen,m,toggle,quit); };
 auto tap=[&](unsigned k){SwitchMenu::MarkPresented(gen);input(0);input(k);input(0);};
 input(touchpad|options);input(0);input(cross);assert(menu.captures_game_input() && !quit);
 tap(down);tap(down);tap(cross);assert(nav.page==1);
 tap(cross);assert(m[0]==1 && m[1]==0);tap(cross);assert(m==original);
 tap(down);tap(cross);assert(m[2]==3 && m[3]==2);tap(cross);assert(m==original);
 tap(circle);tap(down);tap(cross);assert(nav.page==2);
 tap(cross);tap(down);tap(cross);tap(circle);assert(writes==0);
 tap(cross);assert(nav.filter==-1&&nav.res==-1);tap(cross);tap(down);tap(cross);
 tap(down);tap(down);session_title=30;tap(cross);assert(nav.error && writes==0);session_title=1259;
 fail=true;tap(cross);assert(nav.error && writes==0);fail=false;tap(cross);
 assert(nav.page==0 && writes==1 && saved.resolution==0&&saved.upscaling_filter==0);
 tap(down);tap(cross);assert(nav.page==7);tap(down);tap(cross);assert(nav.page==4);
 tap(cross);tap(down);tap(cross);tap(cross);tap(down);tap(down);tap(cross);
 assert(writes==2&&saved.other==42&&saved.resolution==0&&saved.vibration==1&&saved.mute==0);
 assert(nav.page==7);tap(circle);tap(down);tap(cross);assert(nav.page==3&&!quit);tap(circle);assert(!quit);
 SwitchMenu::MarkPresented(gen);input(cross);SwitchMenu::MarkPresented(gen);input(cross);assert(!quit);tap(cross);
 assert(!menu.captures_game_input()&&quit);
 quit=false;tap(touchpad|options);tap(down);tap(cross);assert(nav.page==5);
 tap(cross);assert(!menu.captures_game_input()&&toggle&&!quit);
 puts("PASS navigation, both swaps, discard, save and reload, stale title, save failure, hold and exit, FPS");
}
