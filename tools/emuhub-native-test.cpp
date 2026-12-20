#include "menu.hpp"
#include <cassert>
#include <cstdio>
#include <cstring>
int main(){
 using namespace Eden;
 using namespace emuhub_switch_menu;
 State menu;
 Quick::Navigator nav;
 ButtonMapping m=kDefaultMapping;
 unsigned gen=0;bool toggle=false,quit=false;
 auto input=[&](unsigned k){nav.consume(menu,k,gen,m,toggle,quit);};
 auto tap=[&](unsigned k){SwitchMenu::MarkPresented(gen);input(0);input(k);input(0);};
 tap(touchpad|options);tap(up);tap(up);tap(cross);assert(nav.page==7);
 tap(cross);assert(nav.page==6);
 for(int cat=0;cat<5;++cat){
    auto& d=nav.dialog;assert(d.selected==cat);
    tap(cross);assert(d.editing);
    int n=d.index.size();
    assert(n>0);
    for(int i=0;i<n;++i){
       auto frame=NativeView::read();assert(frame.generation==gen&&frame.cursor<frame.count&&frame.count<=6);
       const auto j=d.index[i];auto v=d.rows[j].value;tap(128);assert(d.rows[j].value!=v);tap(64);assert(d.rows[j].value==v);
       tap(down);
    }
    tap(circle);assert(!d.editing&&!writes);tap(down);
 }
 tap(cross);assert(nav.page==7);tap(cross);tap(cross);tap(cross);tap(up);tap(up);
 session_title=5;tap(cross);assert(nav.dialog.error&&!writes);
 session_title=1259;fail=true;tap(cross);assert(nav.dialog.error&&!writes);fail=false;
 saved.resolution=5;tap(cross);assert(nav.dialog.error&&!writes&&saved.resolution==5);
 saved.resolution=-1;saved.mute=1;tap(cross);assert(!nav.dialog.editing&&writes==1&&saved.resolution==0&&saved.mute==1);
 tap(circle);tap(down);tap(cross);assert(nav.page==4);tap(circle);assert(nav.page==7);tap(circle);assert(nav.page==0&&nav.row==4);
 tap(down);tap(cross);assert(!quit);tap(circle);assert(nav.row==5);tap(cross);tap(cross);assert(quit);
 puts("PASS native categories, all rows, reverse, scroll, discard, changed title, conflict, write error, merge, back, confirmed exit");
}
