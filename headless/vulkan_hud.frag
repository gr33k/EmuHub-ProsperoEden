// SPDX-License-Identifier: GPL-3.0-or-later
#version 450
#extension GL_GOOGLE_include_directive : enable
layout(push_constant) uniform Text { uint glyphs[28]; uint width; uint x; uint y; uint loading; } text;
// The loading screen's picture (loading_art.h); the overlay does not read it.
layout(set = 0, binding = 0) uniform sampler2D loading_art;
layout(location = 0) out vec4 color;
#include "loading_text.glsl"
#include "loading_scene.glsl"
void main() {
    // Vulkan push-constant arrays require dynamically uniform indices. Load
    // each word at a constant index before the per-pixel local-array lookup.
    uint glyphs[28] = uint[28](
        text.glyphs[0], text.glyphs[1], text.glyphs[2], text.glyphs[3],
        text.glyphs[4], text.glyphs[5], text.glyphs[6], text.glyphs[7],
        text.glyphs[8], text.glyphs[9], text.glyphs[10], text.glyphs[11],
        text.glyphs[12], text.glyphs[13], text.glyphs[14], text.glyphs[15],
        text.glyphs[16], text.glyphs[17], text.glyphs[18], text.glyphs[19],
        text.glyphs[20], text.glyphs[21], text.glyphs[22], text.glyphs[23],
        text.glyphs[24], text.glyphs[25], text.glyphs[26], text.glyphs[27]);
    // The loading screen owns the small numbers; the overlay marks its snapshot with a bit the
    // loading path never sets, so the two are told apart here (hud.h, kHudOverlayFlag).
    if ((text.loading & 0xff000000u)==0xee000000u) {
        int row=int(text.loading&15u);
        bool selected=(text.loading&16u)!=0u,confirm=(text.loading&32u)!=0u;
        float scale=float(text.width)/1080.;
        vec2 p=(gl_FragCoord.xy-vec2(text.x,text.y))/scale;
        float x=p.x,y=p.y;
        vec3 base=vec3(.031,.057,.127),cyan=vec3(.36,.88,1.);
        if (row==8){
            int k=clamp(int(x),0,159);
            uint idx=(glyphs[k/8]>>uint((k%8)*4))&15u;
            vec3 rgb=base;
            switch(idx){ case 0u:rgb=vec3(0.9294,0.9529,0.9608);break;case 1u:rgb=vec3(0.8353,0.8510,0.8745);break;case 2u:rgb=vec3(0.3333,0.7725,0.9333);break;case 3u:rgb=vec3(0.6353,0.5725,0.6392);break;case 4u:rgb=vec3(0.1490,0.5490,0.9098);break;case 5u:rgb=vec3(0.7804,0.2667,0.1373);break;case 6u:rgb=vec3(0.3647,0.2510,0.4235);break;case 7u:rgb=vec3(0.1412,0.2157,0.5137);break;case 8u:rgb=vec3(0.0118,0.2431,0.8392);break;case 9u:rgb=vec3(0.0353,0.0706,0.2275);break;case 10u:rgb=vec3(0.0627,0.0588,0.1333);break;case 11u:rgb=vec3(0.0314,0.0588,0.1333);break;case 12u:rgb=vec3(0.0314,0.0588,0.1255);break;case 13u:rgb=vec3(0.0314,0.0588,0.1216);break;case 14u:rgb=vec3(0.0118,0.0588,0.3922);break;case 15u:rgb=vec3(0.1137,0.0392,0.2000);break; }
            color=vec4(rgb,1.);return;
        }
        vec3 bg=base,ink=vec3(.93,.96,1.);
        float left=77.,px=3.,top=25.;
        if(x<3.||x>797.)bg=vec3(.12,.18,.31);
        if(row==0){
            if(y<5.)bg=mix(cyan,vec3(.54,.48,1.),x/800.);
            if(abs(y-49.)<9.&&x+.46*y>230.&&x+.46*y<290.&&mod(x+.46*y-230.,15.)<9.)bg=vec3(.43,.74,1.);
            ink=vec3(.69,.94,1.);left=280.;top=37.;
            if(x>441.){left=766.-float(22)*14.;px=1.75;top=42.;ink=vec3(.69,.78,.94);}
        }else if(row==6){
            if(y<2.&&x>31.&&x<769.)bg=vec3(.19,.26,.39);
            if(y>74.)bg=vec3(.12,.18,.31);
            vec2 a=abs(p-vec2(54.,37.)),b=p-vec2(314.,37.);
            if(max(a.x,a.y)<11.)bg=mix(bg,vec3(.48,.76,1.),1.-smoothstep(1.9,3.4,abs(a.x-a.y)));
            bg=mix(bg,vec3(1.,.53,.72),1.-smoothstep(1.7,3.1,abs(length(b)-11.)));
            left=81.;px=2.5;top=28.;
        }else if(confirm){
            left=46.;px=row==1?3.:2.5;
            if(row>1)ink=vec3(1.,.79,.54);
        }else{
            vec2 d=abs(p-vec2(400.,36.))-vec2(359.,22.);
            float r=length(max(d,0.))+min(max(d.x,d.y),0.)-9.;
            if(r<0.&&glyphs[0]!=0u)bg=selected?mix(vec3(.085,.37,.64),vec3(.095,.21,.45),x/800.):vec3(.085,.13,.225);
            if(selected){
                if(x<37.&&r<0.)bg=cyan;
                if(abs(abs(y-36.)+(x-56.)-7.)<2.6&&abs(y-36.)<10.)bg=cyan;
            }
            if(row==5 && (text.loading&64u)!=0u){left=36.;ink=vec3(.63,.82,.96);px=2.25;top=27.;bg=(x<3.||x>797.)?vec3(.12,.18,.31):base;}
        }
        vec2 local=p-vec2(left,top);
        if(local.x>=0.&&local.y>=0.&&local.y<8.*px){
            ivec2 cell=ivec2(local/px);
            int i=cell.x/8;
            uint word=0u;
            if(row==0&&x>441.){ switch(i){case 0:word=80u;break;case 1:word=82u;break;case 2:word=79u;break;case 3:word=83u;break;case 4:word=80u;break;case 5:word=69u;break;case 6:word=82u;break;case 7:word=79u;break;case 8:word=69u;break;case 9:word=68u;break;case 10:word=69u;break;case 11:word=78u;break;case 12:word=32u;break;case 13:word=49u;break;case 14:word=46u;break;case 15:word=48u;break;case 16:word=48u;break;case 17:word=53u;break;case 18:word=46u;break;case 19:word=48u;break;case 20:word=48u;break;case 21:word=48u;break;} }
            else if(i<28)word=glyphs[i];
            uvec2 bits=uvec2(0);
            switch(word){ case 65u:bits=uvec2(1667446300u,6513535u);break;
case 66u:bits=uvec2(1063478079u,4154211u);break;
case 67u:bits=uvec2(50554428u,3958275u);break;
case 68u:bits=uvec2(1667445535u,2044771u);break;
case 69u:bits=uvec2(1057162111u,8323843u);break;
case 70u:bits=uvec2(1057162111u,197379u);break;
case 71u:bits=uvec2(1929578108u,8152675u);break;
case 72u:bits=uvec2(2137219939u,6513507u);break;
case 73u:bits=uvec2(404232318u,8263704u);break;
case 74u:bits=uvec2(1616928864u,4088672u);break;
case 75u:bits=uvec2(253440867u,7551775u);break;
case 76u:bits=uvec2(101058054u,8259078u);break;
case 77u:bits=uvec2(1803515747u,6513515u);break;
case 78u:bits=uvec2(2070898531u,6513523u);break;
case 79u:bits=uvec2(1667457854u,4088675u);break;
case 80u:bits=uvec2(1667457855u,197439u);break;
case 81u:bits=uvec2(1667457854u,6173563u);break;
case 82u:bits=uvec2(1935893311u,7551775u);break;
case 83u:bits=uvec2(1040409406u,4088672u);break;
case 84u:bits=uvec2(404232318u,1579032u);break;
case 85u:bits=uvec2(1667457891u,4088675u);break;
case 86u:bits=uvec2(2003002211u,531518u);break;
case 87u:bits=uvec2(1802201963u,2258815u);break;
case 88u:bits=uvec2(473326435u,6513462u);break;
case 89u:bits=uvec2(1013343846u,1579032u);break;
case 90u:bits=uvec2(473460863u,8324878u);break;
case 48u:bits=uvec2(1667445276u,1844835u);break;
case 49u:bits=uvec2(404233240u,8263704u);break;
case 50u:bits=uvec2(1013998398u,8324894u);break;
case 51u:bits=uvec2(1008218238u,4088672u);break;
case 52u:bits=uvec2(859192376u,3158143u);break;
case 53u:bits=uvec2(1614742335u,4088672u);break;
case 54u:bits=uvec2(1057162812u,4088675u);break;
case 55u:bits=uvec2(405824383u,789516u);break;
case 56u:bits=uvec2(505881374u,4088185u);break;
case 57u:bits=uvec2(2120442686u,1978464u);break;
case 46u:bits=uvec2(0u,789504u);break;
case 63u:bits=uvec2(811827006u,1835036u);break;
case 33u:bits=uvec2(203168796u,786444u);break;
case 47u:bits=uvec2(135274560u,66052u);break;
case 43u:bits=uvec2(2115508224u,6168u);break;
case 45u:bits=uvec2(2113929216u,0u);break;
case 58u:bits=uvec2(789504u,3084u);break; }
            if((((cell.y<4?bits.x:bits.y)>>uint((cell.y%4)*8+(cell.x%8)))&1u)!=0u)bg=ink;
        }
        color=vec4(bg,1.);
        return;
    }
    if (text.loading != 0u && (text.loading & 0x80000000u) == 0u) {
        // The loading screen: x and y carry the picture's size, loading the milliseconds since
        // it began (plus one), the glyphs' words what the start is doing (hud.h). Vulkan counts
        // rows from the top.
        vec2 size = vec2(float(text.x), float(text.y));
        // Continue the EmuHub brand during the provider's existing startup pass.
        vec2 p=(gl_FragCoord.xy-.5*size)*1080./size.y;
        float time=float(text.loading-1u)*.001;
        float head=time>=1000. ? 0. : 104.*sin(2.55*time);
        float line=length(vec2(max(abs(p.x)-128.,0.),p.y-92.));
        float light=exp(-.00035*(p.x-head)*(p.x-head));
        vec3 glow=mix(vec3(.19,.29,.54),vec3(.35,.87,1.),light);
        color=vec4(vec3(8.,15.,32.)/255.+glow*(.87*(1.-smoothstep(1.,2.5,line))+.11*exp(-.15*line)),1.);
        return;
    }
    // The overlay: x and y are its box's top left corner in this picture, width the picture's
    // height (vulkan_hud_draw.inc sets all three). Everything is laid out for a picture 1080
    // rows high; unit is how far one of those rows reaches here. The chip's scale comes from the
    // size field in `loading` (2, 3 or 4 for 1x, 1.5x or 2x; hud.h, HudSizeField), so every size
    // below is taken that many times over. The colour bit says the line is drawn in its inks.
    const float unit = float(text.width) / 1080.0;
    const float scale = float((text.loading >> 28) & 7u) * 0.5;
    const bool colors = (text.loading & 0x08000000u) != 0u;
    // Vulkan counts rows from the top, hud_pick (like loading_scene) from the bottom left.
    const vec2 pixel = vec2(gl_FragCoord.x, float(text.width) - gl_FragCoord.y);
    const vec2 at = vec2(float(text.x) + kHudPadUnits * unit * scale,
                         float(text.width) - (float(text.y) + kHudBaselineUnits * unit * scale));
    Pick pick = Pick(-1, 0, vec2(0.0), 1.0);
    hud_pick(pick, glyphs, pixel, at, kHudCapUnits * unit * scale);
    const float cover = pick_cover(pick);
    // The chip the line stands in, walked out here because Vulkan's push constants have no room
    // left to carry it: this pixel's place in the box, and the box's own size in this picture.
    const bool menu = (text.loading & 0x04000000u) != 0u;
    const vec2 box = menu ? vec2(800.0 * unit, 40.0 * unit) :
        vec2(hud_line_width(glyphs, kHudCapUnits * unit * scale) +
                 2.0 * kHudPadUnits * unit * scale,
             kHudBoxUnits * unit * scale);
    const vec4 panel = hud_panel(gl_FragCoord.xy - vec2(float(text.x), float(text.y)), box);
    // The line in its inks when colours are on, in the one ink when they are off.
    const vec3 ink = colors ? hud_ink(pick.ink) : kHudInk;
    color = vec4(mix(panel.rgb, ink, cover), mix(panel.a, 1.0, cover));
}
