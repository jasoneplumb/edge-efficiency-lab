// Scratch variant of uno_q_wake.ino for issue #57: the same heartbeat, boot marker, arm and wake pulse,
// plus the RAM probe block (#55) and four RPCs over the Bridge. NOT the independent sketch: it depends on
// the Bridge library and may behave differently while Linux is asleep.
//   eel_millis()        -> millis() at the last loop pass
//   eel_loops()         -> loop passes since start
//   eel_arm(delay_ms)   -> arm the one-shot countdown over RPC (in place of the D4 line); returns 1 if armed
//   eel_fired()         -> how many times the countdown has fired
// When the countdown fires it pulses D2 as before and sends BURST notifications to Linux over the Bridge UART.
#include <Arduino_RouterBridge.h>
const int WAKE=2, HEART=3, ARM=4, BOOT=5;
const uint32_t PULSE_MS=200, HEART_MS=250, BURST=20, BURST_GAP_MS=50;
volatile uint32_t eel_probe[5]={0xEE1C0DE5u,0x5EED0002u,0,0,0};   // [2] millis  [3] loops  [4] fired
volatile uint32_t rpcDelay=0; volatile bool rpcArm=false;
uint32_t startMs, nextHeart, due, pulseEnd, nextBurst, burstLeft=0;
bool armed=false, pulsing=false, level=false, prevArm=false, bootHigh=true;
static bool reached(uint32_t n,uint32_t d){return (int32_t)(n-d)>=0;}
uint32_t rpc_millis(){return eel_probe[2];}
uint32_t rpc_loops(){return eel_probe[3];}
uint32_t rpc_fired(){return eel_probe[4];}
int rpc_arm(int delay_ms){ if(delay_ms<1000||delay_ms>120000||rpcArm) return 0; rpcDelay=(uint32_t)delay_ms; rpcArm=true; return 1; }
void setup(){
  pinMode(WAKE,OUTPUT); digitalWrite(WAKE,LOW);
  pinMode(HEART,OUTPUT); digitalWrite(HEART,LOW);
  pinMode(BOOT,OUTPUT); digitalWrite(BOOT,HIGH);
  pinMode(ARM,INPUT_PULLUP);
  startMs=millis(); nextHeart=startMs+HEART_MS;
  prevArm=(digitalRead(ARM)==LOW);
  Bridge.begin();
  Bridge.provide("eel_millis", rpc_millis);
  Bridge.provide("eel_loops", rpc_loops);
  Bridge.provide("eel_fired", rpc_fired);
  Bridge.provide("eel_arm", rpc_arm);
}
void loop(){
  uint32_t n=millis(); bool a=(digitalRead(ARM)==LOW);
  eel_probe[2]=n; eel_probe[3]++;
  if(bootHigh && reached(n,startMs+1000)){digitalWrite(BOOT,LOW);bootHigh=false;}
  if(reached(n,nextHeart)){level=!level;digitalWrite(HEART,level);nextHeart=n+HEART_MS;}
  if(rpcArm && !armed && !pulsing){armed=true;due=n+rpcDelay;rpcArm=false;}
  if(a && !prevArm && !armed && !pulsing){armed=true;due=n+20000;}
  prevArm=a;
  if(armed && reached(n,due)){armed=false;pulsing=true;digitalWrite(WAKE,HIGH);pulseEnd=n+PULSE_MS;eel_probe[4]++;burstLeft=BURST;nextBurst=n;}
  if(pulsing && reached(n,pulseEnd)){digitalWrite(WAKE,LOW);pulsing=false;}
  if(burstLeft && reached(n,nextBurst)){Bridge.notify("eel_wake",(int)burstLeft);burstLeft--;nextBurst=n+BURST_GAP_MS;}
  delay(1);
}
