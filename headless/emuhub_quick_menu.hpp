#pragma once
#include "settings_store.h"
#include "switch_menu_view.h"
#include "emuhub_native_settings.h"
namespace Eden::Quick {
// One controller writer. Graphics receives only a snapshot in the existing view word.
struct Navigator {
    Native::Dialog dialog;
    unsigned page=0, row=0, prior=0, origin=0;
    int res=-1, filter=-1, mute=-1, rumble=-1;
    uint64_t title=0;
    bool error=false;
    unsigned snapshot(const ButtonMapping& m) const {
        return (unsigned(mute+1)<<26)|(unsigned(rumble+1)<<28)|(page<<9)|(row<<12)|(unsigned(res+1)<<15)|(unsigned(filter+1)<<19)|
               (unsigned(error)<<23)|(unsigned(m[game_a]==pad_cross)<<24)|
               (unsigned(m[game_x]==pad_square)<<25);
    }
    void back() { page=0; row=origin; error=false; }
    void open(unsigned p) {origin=row; row=0; page=p;}
    void load(){
        title=session_title.load();
        const auto g=LoadGameSettings(title);
        mute=g.mute;rumble=g.vibration;res=g.resolution; filter=g.upscaling_filter; error=false;
    }
    bool apply(){
        if (!title || title!=session_title.load()) return false;
        auto g=LoadGameSettings(title);
        if(page==2){g.resolution=res; g.upscaling_filter=filter;}
        else {g.mute=mute;g.vibration=rumble;}
        if (!SaveGameSettings(title,g)) return false;
        const auto v=LoadGameSettings(title);
        return page==2 ? v.resolution==res && v.upscaling_filter==filter :
                         v.mute==mute && v.vibration==rumble;
    }
    template <class Toggle,class Exit>
    bool consume(emuhub_switch_menu::State& menu, unsigned key, unsigned& gen,
                 ButtonMapping& map, Toggle& toggle, Exit& exit_request) {
        using namespace emuhub_switch_menu;
        unsigned rising=key&~prior;
        prior=key;
        bool opened=false;
        if (!menu.captures_game_input()) {
            if(menu.consume(key)!=Action::opened) return false;
            page=row=origin=0; error=false;res=filter=-1;opened=true;
        } else {
            if (!SwitchMenu::Visible(gen) || (key&(touchpad|options)) || !rising) return false;
            auto close=[&](){menu.reset();};
            if(page==6) {
                if(!dialog.input(rising)){page=7;row=0;}
            } else if (rising & circle) {
                if(page==4){page=7;row=1;}
                else if(page)back();else close();
            }
            else if (page==3) {
                if (!(rising&cross)) return false;
                close();exit_request=true;
            } else if (rising & (up|down)) {
                unsigned count=page==0?6:(page==1||page==7)?3:page==5?2:5;
                row=(row+((rising&down)?1:count-1))%count;
            } else if (rising & cross) {
                if(page==0){
                    if(row==0)close();
                    else if(row==1)open(5);
                    else if(row==2)open(1);
                    else if(row==3){load();open(2);}
                    else if(row==4)open(7);
                    else open(3);
                } else if(page==7) {
                    if(row==0){dialog={};dialog.title=session_title.load();page=6;row=0;}
                    else if(row==1){load();page=4;row=0;}
                    else back();
                } else if(page==1) {
                    if(row==0)std::swap(map[game_a],map[game_b]);
                    if(row==1)std::swap(map[game_x],map[game_y]);
                    if(row==2)back();
                } else if(page==5){
                    if(row==0){toggle=true;close();}else back();
                } else if(page==4){
                    error=false;
                    if(row==0)mute=(mute+2)%3-1;
                    if(row==1)rumble=(rumble+2)%3-1;
                    if(row==2)mute=rumble=-1;
                    if(row==3){if(apply()){page=7;row=1;}else error=true;}
                    if(page==4 && row==4){page=7;row=1;}
                } else if(page==2) {
                    error=false;
                    if(row==0)res=(res+2)%(int(std::size(kResolutionKeys))+1)-1;
                    if(row==1)filter=(filter+2)%(int(std::size(kUpscalingFilterKeys))+1)-1;
                    if(row==2)res=filter=-1;
                    if(row==3){if(apply())back();else error=true;}
                    if(page==2 && row==4)back();
                }
            } else return false;
        }
        const auto next=++SwitchMenu::generation;
        if(page==6)dialog.draw(next);
        SwitchMenu::view.store((uint64_t(next)<<32)|snapshot(map)|unsigned(menu.page()),std::memory_order_release);
        gen=next;
        return opened;
    }
};
inline Navigator navigator;
}
