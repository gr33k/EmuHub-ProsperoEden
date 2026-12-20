// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "emuhub_native_frame.h"
#include "emuhub_native_model.h"
namespace Eden::Quick::Native {
// Reuse the launcher's game_options model without acquiring a second display,
// audio or input context. The provider remains in the current game.
struct Dialog {
    static constexpr int categories[]={category_video,category_performance,category_audio,category_controls,category_language};
    static constexpr const char* headings[]={"VIDEO","SPEED","AUDIO","PAD","LANG"};
    static constexpr const char* labels[]={"VIDEO","PERFORMANCE","AUDIO","CONTROLS","LANGUAGE","BACK"};
    int selected=0, pos=0, first=0;
    bool editing=false,error=false;
    uint64_t title=0;
    GameSettings original{},pending{};
    std::vector<Option> rows;
    std::vector<int> index;
    int category() const { return categories[selected]; }
    std::vector<Option> model(const GameSettings& g) const {
        Services services;
        return options(category(),g,Preferences{},services,{"60 Hz","120 Hz"});
    }
    void enter() {
        original=LoadGameSettings(title);
        pending=original;
        rows=model(pending);
        index.clear();
        for(int i=0;i<int(rows.size());++i){
            // Launcher-only renderer, presets, seed keyboard and remapping wizard
            // cannot run alongside the guest. Keep their stored values intact.
            if(category()==category_video && (i==0 || rows[i].name=="Post-processing")) continue;
            if(category()==category_controls && i==kMappingRow) continue;
            if(!rows[i].locked && !rows[i].values.empty()) index.push_back(i);
        }
        editing=true;pos=first=0;error=false;
    }
    bool apply() {
        if(!title || title!=session_title.load()) return false;
        auto current=LoadGameSettings(title);
        const auto before=model(original),actual=model(current);
        if(before.size()!=rows.size()||actual.size()!=rows.size())return false;
        bool changed=false;
        for(auto i:index){
            if(before[i].value==rows[i].value)continue;
            if(before[i].value!=actual[i].value)return false;
            current=with_option(current,category(),i,rows[i].value,Preferences{});
            changed=true;
        }
        if(!changed)return true;
        if(title!=session_title.load() || !SaveGameSettings(title,current))return false;
        const auto saved=model(LoadGameSettings(title));
        for(auto i:index)if(before[i].value!=rows[i].value && saved[i].value!=rows[i].value)return false;
        return true;
    }
    bool input(unsigned key){
        using namespace emuhub_switch_menu;
        if(key&circle){
            if(!editing)return false;
            editing=error=false;return true;
        }
        if(!editing) {
            if(key&up)selected=(selected+5)%6;
            else if(key&down)selected=(selected+1)%6;
            else if(key&cross){if(selected==5)return false;enter();}
            return true;
        }
        int size=int(index.size());
        if(key&(up|down)){
            pos=(pos+((key&down)?1:size+1))%(size+2);
            if(pos<size)first=std::clamp(first,std::max(0,pos-3),pos);
            return true;
        }
        if(pos==size && (key&cross)){
            error=!apply();
            if(!error)editing=false;
        }else if(pos==size+1 && (key&cross))editing=error=false;
        else if(pos<size && (key&(cross|64u|128u))){
            const int i=index[pos],n=int(rows[i].values.size())+1;
            int val=(rows[i].value+1+((key&64u)?n-1:1))%n-1;
            pending=with_option(pending,category(),i,val,Preferences{});
            rows=model(pending);error=false;
        }
        return true;
    }
    static std::string compact(std::string s){
        if(s=="Asynchronous shaders (Vulkan)")return "ASYNC SHADERS";
        if(s=="Skip CPU invalidation")return "SKIP INVALIDATION";
        if(s=="Faster GPU emulation")return "FASTER GPU";
        if(s=="Faster CPU emulation")return "FASTER CPU";
        if(s=="Upscaling filter")return "UPSCALING";
        if(s=="Controller type")return "PAD TYPE";
        for(auto& c:s){
            if(c>='a'&&c<='z')c=char(c-32);
            if(c=='%')c=' ';
        }
        if(!s.empty()&&s.back()==' '){s.pop_back();s+=" PCT";}
        return s;
    }
    void draw(unsigned gen)const{
        NativeView::Frame f{};
        f.generation=gen;
        auto set=[&](int r,const std::string& text){
            const int slot=r==6?7:r;
            text.copy(f.line[slot],r==0?6:26);
        };
        if(!editing){
            set(0,"EDEN");
            for(int i=0;i<6;++i)set(i+1,labels[i]);
            f.count=6;f.cursor=selected;
        }else{
            auto size=int(index.size()),shown=std::min(4,size-first);
            set(0,headings[selected]);
            for(int j=0;j<shown;++j){
                auto& entry=rows[index[j+first]];
                auto name=compact(entry.name);
                auto value=entry.value<0?"DEFAULT":compact(pick(entry.values,entry.value));
                if(value.size()>15)value.resize(15);
                name.resize(23-value.size(),' ');
                set(j+1,name+" "+value);
            }
            std::string hint=error?"SAVE FAILED - RETRY":"SAVE FOR NEXT LAUNCH";
            if(size>4 && !error) hint="SAVE     "+std::to_string(first+1)+"-"+std::to_string(first+shown)+" OF "+std::to_string(size);
            set(shown+1,hint);set(shown+2,"DISCARD AND GO BACK");
            f.count=shown+2;f.cursor=pos<size?pos-first:shown+pos-size;
        }
        std::string("SELECT       BACK").copy(f.line[6],28);
        NativeView::publish(f);
    }
};
}
