#include <cassert>
#include "../headless/emuhub_options_gate.h"
int main(){
 using Eden::Quick::OptionsGate;
 for(int j=0;j<135;j++){
  OptionsGate g;
  assert(!g.sample(0,true,false));
  assert(!g.sample(j*1000,true,false));
  assert(!g.sample(j*1000+1,true,true));
  assert(!g.sample(j*1000+2,false,true));
  assert(!g.sample(j*1000+3,false,false));
 }
 OptionsGate g;
 assert(!g.sample(0,true,false));
 assert(g.sample(50000,false,false));
 assert(g.sample(94000,false,false));
 assert(!g.sample(97000,false,false));
 assert(!g.sample(100000,true,false));
 assert(g.sample(240000,true,false));
 assert(!g.sample(241000,false,false));
 assert(!g.sample(250000,true,false));
 assert(!g.sample(251000,true,true));
 assert(!g.sample(252000,false,false));
 // No ghost tap after clock reset or disconnect.
 assert(!g.sample(260000,true,false));
 assert(!g.sample(1000,false,false));
 assert(!g.sample(1500,false,false));
 assert(!g.sample(2000,true,false));
 assert(!g.sample(5000,false,true));
 assert(!g.sample(7000,false,false));
}
