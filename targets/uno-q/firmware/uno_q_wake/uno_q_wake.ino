// Arduino UNO Q, STM32U585. Startup mode = Immediate. No Bridge dependency.
// D2 -> Q1 gate through selector; D3 heartbeat; D4 active-low arm; D5 boot marker.
const int WAKE=2, HEART=3, ARM=4, BOOT=5;
const uint32_t DELAY_MS=20000, PULSE_MS=200, HEART_MS=250;
uint32_t startMs, nextHeart, due, pulseEnd;
bool armed=false, pulsing=false, level=false, prevArm=false, bootHigh=true;
static bool reached(uint32_t n,uint32_t d){return (int32_t)(n-d)>=0;}
void setup(){
  pinMode(WAKE,OUTPUT); digitalWrite(WAKE,LOW);
  pinMode(HEART,OUTPUT); digitalWrite(HEART,LOW);
  pinMode(BOOT,OUTPUT); digitalWrite(BOOT,HIGH);
  pinMode(ARM,INPUT_PULLUP);
  startMs=millis(); nextHeart=startMs+HEART_MS;
  prevArm=(digitalRead(ARM)==LOW); // held-low at boot does not arm
}
void loop(){
  uint32_t n=millis(); bool a=(digitalRead(ARM)==LOW);
  if(bootHigh && reached(n,startMs+1000)){digitalWrite(BOOT,LOW);bootHigh=false;}
  if(reached(n,nextHeart)){level=!level;digitalWrite(HEART,level);nextHeart=n+HEART_MS;}
  if(a && !prevArm && !armed && !pulsing){armed=true;due=n+DELAY_MS;}
  prevArm=a;
  if(armed && reached(n,due)){armed=false;pulsing=true;digitalWrite(WAKE,HIGH);pulseEnd=n+PULSE_MS;}
  if(pulsing && reached(n,pulseEnd)){digitalWrite(WAKE,LOW);pulsing=false;}
  delay(1);
}
