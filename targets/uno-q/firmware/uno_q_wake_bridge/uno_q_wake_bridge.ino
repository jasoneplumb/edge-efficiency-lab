// Arduino UNO Q, STM32U585. Startup mode = Wait for Linux: wait_linux_boot=yes (issue #78). DEPENDS ON THE BRIDGE
// (issues #55, #57). Built Immediate it is lost at every restart of the board: a Linux reboot and a power cycle
// both reset the STM32, and setup() then sends Bridge.begin()'s one $/reset before the router has opened the UART
// and waits for its answer for ever, so loop() never runs and no RPC is registered. Wait for Linux holds the sketch
// in the loader until arduino-router's unit raises the MPU-booted line after the router starts. The router keeps
// registrations in memory: one restarted on its own forgets them while the sketch runs on; reset the STM32 then.
// The Bridge variant of uno_q_wake.ino: the same pins, heartbeat, boot marker, D4 arm and wake pulse, the same
// probe block, and two RPCs. It is NOT the independent sketch of SPEC REQ-011: it needs arduino-router on Linux,
// Bridge.begin() waits for the router's answer, and it may behave differently while Linux is asleep.
// D2 -> Q1 gate through selector; D3 heartbeat; D4 active-low arm; D5 boot marker.
//   eel_state()        -> [layout, variant, millis() at the last loop pass, loop passes, wake pulses started,
//                          arm state: 0 idle, 1 counting, 2 firing]
//   eel_arm(delay_ms)  -> 1 armed; 0 refused, a countdown is counting or firing; -1 refused, delay out of range
//   eel_arm_burst(delay_ms, burst) -> as eel_arm, for a countdown that sends `burst` notifications, not BURST;
//                          -2 refused, burst outside BURST_MIN to BURST_MAX (issue #98). The delay is checked first.
// All three are provide_safe: answered in the loop thread between passes, so eel_state is one snapshot and an arm
// cannot race the loop. When the countdown fires: the D2 pulse, and BURST notifications to Linux over the
// Bridge UART, 50 ms apart, which woke Linux from s2idle on 2026-11-16 when that UART's power/wakeup was enabled;
// eel_arm and the D4 line send BURST, eel_arm_burst the count it was given. Which of them wakes Linux is not known.
#include <Arduino_RouterBridge.h>
const int WAKE=2, HEART=3, ARM=4, BOOT=5;
const uint32_t DELAY_MS=20000, PULSE_MS=200, HEART_MS=250, BURST=20, BURST_GAP_MS=50;
const int ARM_MIN_MS=1000, ARM_MAX_MS=120000;
const int BURST_MIN=1, BURST_MAX=20;
uint32_t startMs, nextHeart, due, pulseEnd, nextBurst, burstLeft=0, burst=BURST;
bool armed=false, pulsing=false, level=false, prevArm=false, bootHigh=true;
static bool reached(uint32_t n,uint32_t d){return (int32_t)(n-d)>=0;}
// Probe block: the layout of uno_q_wake.ino. [0] magic [1] layout [2] variant, 2 = this sketch [3] millis() at the
// last loop pass [4] loop passes [5] wake pulses started. No reset counter (D39).
volatile uint32_t eel_probe[6]={0xEE1C0DE5u,0x5EED0003u,2u,0,0,0};
static bool busy(){return armed||pulsing||burstLeft;}
MsgPack::arr_t<uint32_t> rpc_state(){
  MsgPack::arr_t<uint32_t> s;
  for(int i=1;i<6;i++) s.push_back((uint32_t)eel_probe[i]);
  s.push_back(armed?1u:(pulsing||burstLeft)?2u:0u);
  return s;
}
int rpc_arm_burst(int delay_ms, int count){
  if(delay_ms<ARM_MIN_MS||delay_ms>ARM_MAX_MS) return -1;
  if(count<BURST_MIN||count>BURST_MAX) return -2;
  if(busy()) return 0;  // one countdown at a time: a second arm is refused, never queued
  armed=true; due=millis()+(uint32_t)delay_ms; burst=(uint32_t)count; return 1;
}
int rpc_arm(int delay_ms){return rpc_arm_burst(delay_ms,(int)BURST);}
void setup(){
  pinMode(WAKE,OUTPUT); digitalWrite(WAKE,LOW);
  pinMode(HEART,OUTPUT); digitalWrite(HEART,LOW);
  pinMode(BOOT,OUTPUT); digitalWrite(BOOT,HIGH);
  pinMode(ARM,INPUT_PULLUP);
  startMs=millis(); nextHeart=startMs+HEART_MS;
  prevArm=(digitalRead(ARM)==LOW); // held-low at boot does not arm
  Bridge.begin();
  Bridge.provide_safe("eel_state", rpc_state);
  Bridge.provide_safe("eel_arm", rpc_arm);
  Bridge.provide_safe("eel_arm_burst", rpc_arm_burst);
}
void loop(){
  uint32_t n=millis(); bool a=(digitalRead(ARM)==LOW);
  eel_probe[3]=n; eel_probe[4]++;
  if(bootHigh && reached(n,startMs+1000)){digitalWrite(BOOT,LOW);bootHigh=false;}
  if(reached(n,nextHeart)){level=!level;digitalWrite(HEART,level);nextHeart=n+HEART_MS;}
  if(a && !prevArm && !busy()){armed=true;due=n+DELAY_MS;burst=BURST;}
  prevArm=a;
  if(armed && reached(n,due)){armed=false;pulsing=true;digitalWrite(WAKE,HIGH);pulseEnd=n+PULSE_MS;eel_probe[5]++;
    burstLeft=burst;nextBurst=n;}
  if(pulsing && reached(n,pulseEnd)){digitalWrite(WAKE,LOW);pulsing=false;}
  if(burstLeft && reached(n,nextBurst)){Bridge.notify("eel_wake",(int)burstLeft);burstLeft--;nextBurst=n+BURST_GAP_MS;}
  delay(1);
}
