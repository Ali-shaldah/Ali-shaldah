// DoseMemory educational air-only demonstrator. Arduino UNO R3.
// OLED 0x3C, LCD 0x27, DS1302 CLK=A0 DAT=A2 RST=A3.
// EEPROM: last operation saved on STOP or COMPLETED. No real patient use.
// START D6, STOP D7, MEMORY A1; ULN2003 IN1..4 D8..11.
#include <Arduino.h>
#include <DHT.h>
DHT environmentSensor(2, DHT11);
uint32_t lastEnvironment = 0;
#include <Wire.h>
#include <EEPROM.h>
#include <LiquidCrystal_I2C.h>
#include <Adafruit_GFX.h>
#include <avr/pgmspace.h>
#include <string.h>
#include <stddef.h>

LiquidCrystal_I2C lcd(0x27,16,2);
const byte START_PIN=6, STOP_PIN=7, MEM_PIN=A1;
const byte rtcClk=A0, rtcDat=A2, rtcCe=A3;
const uint16_t TOTAL=7855; // Original calibrated 5 mL travel; protective forward limit.
const uint16_t MAX_REVERSE_PER_HOLD=7855; // Protective reverse limit per hold.
// Neither limit is a homing sensor. Verify the mechanical range before running.
const uint32_t STEP_MS=5;
const byte phases[] PROGMEM={1,3,2,6,4,12,8,9};
enum DoseMode : byte {DM_READY, DM_DRAWING, DM_STOPPED, DM_COMPLETE, DM_REVERSE, DM_PAUSED};
struct SavedRecord;
uint16_t checksumRecord(const SavedRecord &r);
uint16_t operationSteps();
const __FlashStringHelper* statusLabel(uint8_t m);
void finishDraw(uint8_t result);
void printVolume(Print &p, uint16_t s);
void rtcRead(byte *a);
bool rtcValid(byte *a);
byte dec(byte n);
DoseMode mode=DM_READY;
bool finalized=false;
uint32_t pausedAt=0;
const uint32_t PAUSE_MS=10000UL;
uint16_t targetCenti=0; // zero = manual
uint32_t lastTelemetry=0;
uint16_t steps=0, lastSteps=0, reverseThisHold=0, operationBase=0;
byte phase=0;
bool stopHeld=false, stopArmed=false;
bool startOld=false, memOld=false, memoryView=false, hasRecord=false;
bool hardwareOK=false, oledOK=false, lcdOK=false;
// One persistent last-operation record. EEPROM.update writes only changed bytes.
struct SavedRecord {
  uint32_t magic;
  char patient[8];
  char drug[11];
  uint16_t steps;
  byte year, month, day, hour, minute, second;
  uint16_t checksum;
};
const uint32_t RECORD_MAGIC=0x444D3236UL;
SavedRecord saved;
char patient[8]="-", drug[11]="-", command[32];
byte used=0; bool overflow=false;
bool savedValid=false;
uint16_t operationSteps(){return steps>operationBase?steps-operationBase:0;}
uint16_t checksumRecord(const SavedRecord &r) {
  const byte *p=(const byte*)&r; uint16_t v=0x4D31;
  for(uint16_t i=0;i<offsetof(SavedRecord,checksum);i++) v=(uint16_t)((v<<3)|(v>>13)) ^ p[i];
  return v;
}
void loadSaved(){
  EEPROM.get(0,saved);
  savedValid=saved.magic==RECORD_MAGIC && saved.checksum==checksumRecord(saved)
    && saved.steps<=TOTAL && saved.patient[7]==0 && saved.drug[10]==0;
  if(savedValid){lastSteps=saved.steps;hasRecord=true;}
}
void printSaved(){
  if(!savedValid){Serial.println(F("No saved operation"));return;}
  Serial.print(F("Patient: "));Serial.println(saved.patient);
  Serial.print(F("Drug: "));Serial.println(saved.drug);
  Serial.print(F("Volume: "));printVolume(Serial,saved.steps);Serial.println();
  Serial.print(F("Date: "));if(saved.day<10)Serial.print('0');Serial.print(saved.day);
  Serial.print('/');if(saved.month<10)Serial.print('0');Serial.print(saved.month);
  Serial.print(F("/20"));if(saved.year<10)Serial.print('0');Serial.println(saved.year);
  Serial.print(F("Result: "));Serial.println((saved.second & 0xC0)==0x40?F("Completed - target reached"):(saved.second & 0xC0)==0x80?F("Completed - target not reached"):(saved.second & 0xC0)==0xC0?F("Completed - manual"):F("Unknown (legacy)"));
  Serial.print(F("Time: "));byte h=saved.hour%12;if(h==0)h=12;
  if(h<10)Serial.print('0');Serial.print(h);Serial.print(':');
  if(saved.minute<10)Serial.print('0');Serial.print(saved.minute);
  Serial.print(saved.hour>=12?F(" PM"):F(" AM"));Serial.println();
}
void saveOperation(){
  byte a[8];rtcRead(a);
  if(!rtcValid(a)){Serial.println(F("RTC invalid - not saved"));return;}
  SavedRecord r={};r.magic=RECORD_MAGIC;
  strcpy(r.patient,patient);strcpy(r.drug,drug);r.steps=operationSteps();
  r.second=dec(a[0]&127) | (targetCenti ? ((uint32_t)operationSteps()*500 >= (uint32_t)targetCenti*TOTAL ? 0x40 : 0x80) : 0xC0);r.minute=dec(a[1]&127);r.hour=dec(a[2]&63);
  r.day=dec(a[3]&63);r.month=dec(a[4]&31);r.year=dec(a[6]);
  r.checksum=checksumRecord(r);
  EEPROM.put(0,r);saved=r;savedValid=true;lastSteps=r.steps;hasRecord=true;
  Serial.println(F("Last operation saved to EEPROM"));
}
uint32_t stopSince=0, lastStep=0, memorySince=0;
// A single 128-byte OLED page instead of the usual 1024-byte framebuffer.
class PageOLED : public Adafruit_GFX {
 public:
  byte pixels[128]; byte page;
  PageOLED():Adafruit_GFX(128,64),page(0) {}
  void drawPixel(int16_t x,int16_t y,uint16_t c) override {
    if(x<0 || x>=128 || y<0 || y>=64 || (y>>3)!=page) return;
    byte mask=1<<(y&7);
    if(c) pixels[x]|=mask; else pixels[x]&=~mask;
  }
  void clearPage(byte p) { page=p; memset(pixels,0,sizeof(pixels)); }
};
PageOLED oled;
const byte initOLED[] PROGMEM={0xAE,0xD5,0x80,0xA8,0x3F,0xD3,0x00,0x40,0x8D,0x14,0x20,0x00,0xA1,0xC8,0xDA,0x12,0x81,0xCF,0xD9,0xF1,0xDB,0x40,0xA4,0xA6,0x2E,0xAF};
bool ack(byte addr) { Wire.beginTransmission(addr); return Wire.endTransmission()==0; }
bool oledBegin() {
  Wire.beginTransmission(0x3C); Wire.write((byte)0);
  for(byte i=0;i<sizeof(initOLED);i++) Wire.write(pgm_read_byte(initOLED+i));
  return Wire.endTransmission()==0;
}
void releaseMotor(){ for(byte p=8;p<=11;p++) digitalWrite(p,LOW); }
void moveMotor(int8_t dir){ phase=(phase+dir+8)&7; byte m=pgm_read_byte(phases+phase); for(byte i=0;i<4;i++) digitalWrite(8+i,(m>>i)&1); }
uint16_t centiML(uint16_t s){return ((uint32_t)s*500+TOTAL/2)/TOTAL;}
void printVolume(Print &p,uint16_t s){uint16_t n=centiML(s); p.print(n/100);p.print('.'); if(n%100<10)p.print('0');p.print(n%100);p.print(F(" mL"));}
const __FlashStringHelper* statusLabel(uint8_t m){switch(m){case DM_DRAWING:return F("START");case DM_PAUSED:return F("PAUSED");case DM_STOPPED:return F("STOP");case DM_COMPLETE:return F("COMPLETED");case DM_REVERSE:return F("REVERSE");default:return F("READY");}}

// Keep the already-tested DS1302 reading implementation; do not reset its time.
void rtcBegin(){digitalWrite(rtcCe,LOW);digitalWrite(rtcClk,LOW);pinMode(rtcCe,OUTPUT);pinMode(rtcClk,OUTPUT);pinMode(rtcDat,INPUT);}
void rtcSend(byte v,bool readNext){pinMode(rtcDat,OUTPUT);for(byte i=0;i<8;i++){digitalWrite(rtcDat,(v>>i)&1);delayMicroseconds(2);digitalWrite(rtcClk,HIGH);delayMicroseconds(2);if(i==7&&readNext)pinMode(rtcDat,INPUT);digitalWrite(rtcClk,LOW);delayMicroseconds(2);}}
byte rtcReceive(bool more){byte v=0;for(byte i=0;i<8;i++){if(digitalRead(rtcDat))v|=1<<i;if(i<7||more){digitalWrite(rtcClk,HIGH);delayMicroseconds(2);digitalWrite(rtcClk,LOW);delayMicroseconds(2);}}return v;}
void rtcRead(byte *a){digitalWrite(rtcCe,HIGH);delayMicroseconds(4);rtcSend(0xBF,true);for(byte i=0;i<8;i++)a[i]=rtcReceive(i<7);digitalWrite(rtcCe,LOW);delayMicroseconds(4);}
byte dec(byte n){return (n>>4)*10+(n&15);}
bool validBCD(byte n,byte low,byte high){return (n&15)<10&&(n>>4)<10&&dec(n)>=low&&dec(n)<=high;}
bool rtcValid(byte *a){return !(a[0]&128)&&!(a[2]&128)&&validBCD(a[0]&127,0,59)&&validBCD(a[1]&127,0,59)&&validBCD(a[2]&63,0,23)&&validBCD(a[3]&63,1,31)&&validBCD(a[4]&31,1,12)&&validBCD(a[6],0,99);}

// LCD shadow buffer: write only changed characters, one per loop.
char desired[32], shown[32];
bool clockPage=false; uint32_t pageSince=0,lastClock=0;
void put2(char *p,byte n){p[0]='0'+n/10;p[1]='0'+n%10;}
void showNames(){memset(desired,' ',32);memcpy_P(desired,PSTR("Patient: "),9);memcpy(desired+9,patient,strlen(patient));memcpy_P(desired+16,PSTR("Drug: "),6);memcpy(desired+22,drug,strlen(drug));}
void showClock(){byte a[8];rtcRead(a);memset(desired,' ',32);if(!rtcValid(a)){memcpy_P(desired,PSTR("RTC not ready"),13);memcpy_P(desired+16,PSTR("Check clock"),11);return;}
  memcpy_P(desired,PSTR("Date: 00/00/2000"),16);put2(desired+6,dec(a[3]&63));put2(desired+9,dec(a[4]&31));put2(desired+14,dec(a[6]));
  byte hour24=dec(a[2]&63); byte hour12=hour24%12; if(hour12==0)hour12=12;
  memcpy_P(desired+16,PSTR("Time: 00:00 AM"),14);put2(desired+22,hour12);put2(desired+25,dec(a[1]&127));desired[28]=(hour24>=12)?'P':'A';
}
void refreshLCD(uint32_t now){if(now-pageSince>=5000){pageSince=now;clockPage=!clockPage;if(clockPage){showClock();lastClock=now;}else showNames();}else if(clockPage&&now-lastClock>=1000){lastClock=now;showClock();}}
bool lcdOne(){if(!lcdOK)return false;for(byte i=0;i<32;i++)if(desired[i]!=shown[i]){lcd.setCursor(i%16,i/16);lcd.write((uint8_t)desired[i]);shown[i]=desired[i];return true;}return false;}

// Incremental SSD1306 refresh: 8 data bytes per I2C transaction.
byte oledPage=0, oledCol=0; bool frameActive=false;
uint16_t frameSteps=0; const __FlashStringHelper* frameLabel=nullptr;
uint32_t lastFrame=0;
void renderPage(){oled.clearPage(oledPage);oled.setTextWrap(false);oled.setTextColor(1);oled.setTextSize(1);oled.setCursor(43,3);oled.print(F("Volume:"));oled.setTextSize(2);oled.setCursor(22,17);printVolume(oled,frameSteps);oled.drawFastHLine(0,40,128,1);byte width=strlen_P(reinterpret_cast<PGM_P>(frameLabel))*12;oled.setCursor((128-width)/2,47);oled.print(frameLabel);}
void displayFault(){hardwareOK=false;releaseMotor();if(mode==DM_DRAWING||mode==DM_REVERSE||mode==DM_PAUSED)mode=DM_STOPPED;Serial.println(F("Display bus fault. Motor locked."));}
void oledOne(uint32_t now){if(!oledOK)return;if(!frameActive){if(now-lastFrame<250)return;lastFrame=now;frameActive=true;oledPage=0;oledCol=0;frameSteps=memoryView?lastSteps:operationSteps();frameLabel=!hardwareOK?F("CHECK"):memoryView?F("MEMORY"):statusLabel(mode);renderPage();}
  if(oledCol==0){Wire.beginTransmission(0x3C);Wire.write((byte)0);Wire.write((byte)0x21);Wire.write((byte)0);Wire.write((byte)127);Wire.write((byte)0x22);Wire.write(oledPage);Wire.write(oledPage);if(Wire.endTransmission()){oledOK=false;displayFault();return;}}
  Wire.beginTransmission(0x3C);Wire.write((byte)0x40);Wire.write(static_cast<const uint8_t*>(oled.pixels+oledCol),static_cast<size_t>(8));if(Wire.endTransmission()){oledOK=false;displayFault();return;}
  oledCol+=8;if(oledCol==128){oledCol=0;if(++oledPage==8)frameActive=false;else renderPage();}
}

void pauseDraw(){releaseMotor();mode=DM_PAUSED;pausedAt=millis();Serial.println(F("STATE=Paused"));}
void reportState(){Serial.print(F("STATE="));if(!hardwareOK)Serial.println(F("Hardware fault"));else if(mode==DM_DRAWING)Serial.println(F("In progress"));else if(mode==DM_PAUSED)Serial.println(F("Paused"));else if(mode==DM_REVERSE)Serial.println(F("Reverse"));else if(finalized)Serial.println(F("Completed"));else Serial.println(F("Ready"));}
bool beginDraw(){
  if(finalized || (mode==DM_PAUSED && millis()-pausedAt>=PAUSE_MS))return false;
  if(!hardwareOK || digitalRead(STOP_PIN)==LOW || mode==DM_DRAWING || mode==DM_REVERSE || steps>=TOTAL) return false;
  if(targetCenti && (centiML(operationSteps())>=targetCenti || targetCenti>centiML(TOTAL-operationBase))) return false;
  mode=DM_DRAWING;memoryView=false;lastStep=millis();Serial.println(F("START: press STOP to stop."));return true;
}
void handleCommand(){command[used]=0;char *v=nullptr,*target=nullptr;byte limit=0;
  if(!strcmp_P(command,PSTR("STOP"))){if(mode==DM_DRAWING){pauseDraw();reverseThisHold=MAX_REVERSE_PER_HOLD;}else if(mode==DM_REVERSE){releaseMotor();mode=DM_STOPPED;reverseThisHold=MAX_REVERSE_PER_HOLD;}return;}
  if(!strcmp_P(command,PSTR("STATUS"))){Serial.print(F("TARGET_OK="));Serial.println(targetCenti);reportState();return;}
  if(!strcmp_P(command,PSTR("READ"))){if(mode==DM_DRAWING || mode==DM_REVERSE || mode==DM_PAUSED){Serial.println(F("BUSY"));return;}printSaved();return;}
  if(mode==DM_DRAWING || mode==DM_REVERSE){Serial.println(F("BUSY"));return;}
  if(!strcmp_P(command,PSTR("START"))){if(!beginDraw())Serial.println(F("START_REJECTED"));return;}
  if(mode==DM_PAUSED){Serial.println(F("BUSY"));return;}
  if(!strcmp_P(command,PSTR("MEMORY"))){memoryView=true;memorySince=millis();printSaved();return;}
  if(!strncmp_P(command,PSTR("TARGET="),7)){
    char *v=command+7; unsigned long n=0; if(!*v){Serial.println(F("TARGET_REJECTED"));return;}
    while(*v){if(*v<'0'||*v>'9'||n>500){Serial.println(F("TARGET_REJECTED"));return;}n=n*10+(*v++-'0');}
    if(n>500 || (n && (n<=centiML(operationSteps()) || n>centiML(TOTAL-operationBase)))){Serial.println(F("TARGET_REJECTED"));return;}
    targetCenti=n;Serial.print(F("TARGET_OK="));Serial.println(targetCenti);return;
  }
  if(!strcmp_P(command,PSTR("NEW_OPERATION"))){
    if(!hardwareOK || mode==DM_DRAWING || mode==DM_REVERSE || digitalRead(STOP_PIN)==LOW || digitalRead(START_PIN)==LOW || steps>=TOTAL){Serial.println(F("NEW_OPERATION_REJECTED"));return;}
    finalized=false;targetCenti=0; operationBase=steps; // Do not reset physical travel counter or safety limit.
    patient[0]=0;drug[0]=0;memoryView=false;mode=DM_READY;
    clockPage=false;pageSince=millis();showNames();
    Serial.println(F("NEW_OPERATION_OK"));return;
  }
  if(!strncmp_P(command,PSTR("PATIENT="),8)){v=command+8;target=patient;limit=7;}
  else if(!strncmp_P(command,PSTR("DRUG="),5)){v=command+5;target=drug;limit=10;}
  else {Serial.println(F("Unknown command"));return;}
  byte n=strlen(v);if(!n||n>limit){Serial.print(F("Max characters: "));Serial.println(limit);return;}
  for(byte i=0;i<n;i++)if((byte)v[i]<32||(byte)v[i]>126){Serial.println(F("Use English letters/ASCII"));return;}
  strcpy(target,v);clockPage=false;pageSince=millis();showNames();Serial.print(F("Saved for this session: "));Serial.println(target);
}
void readSerial(){for(byte i=0;i<4&&Serial.available();i++){char c=Serial.read();if(c=='\r'||c=='\n'){if(overflow)Serial.println(F("Command too long"));else if(used)handleCommand();used=0;overflow=false;}else if(!overflow){if(used<sizeof(command)-1)command[used++]=c;else overflow=true;}}}
void finishDraw(uint8_t result){
  releaseMotor();finalized=true;mode=static_cast<DoseMode>(result);lastSteps=operationSteps();hasRecord=true;
  Serial.print(result==DM_COMPLETE?F("COMPLETED: "):F("STOP: "));
  printVolume(Serial,lastSteps);Serial.println();
  // Save only at a stop/completion, never on every motor step.
  saveOperation();
}

void setup(){for(byte p=8;p<=11;p++){digitalWrite(p,LOW);pinMode(p,OUTPUT);}releaseMotor();pinMode(START_PIN,INPUT_PULLUP);pinMode(STOP_PIN,INPUT_PULLUP);pinMode(MEM_PIN,INPUT_PULLUP);Serial.begin(9600);environmentSensor.begin();rtcBegin();Wire.begin();Wire.setClock(100000UL);
#if defined(WIRE_HAS_TIMEOUT)
  Wire.setWireTimeout(25000,true);
#endif
  lcdOK=ack(0x27);if(lcdOK){lcd.init();lcd.backlight();}else Serial.println(F("LCD not found"));
  oledOK=ack(0x3C)&&oledBegin();if(!oledOK)Serial.println(F("OLED not found"));
  byte a[8];rtcRead(a);hardwareOK=lcdOK&&oledOK&&rtcValid(a);if(!rtcValid(a))Serial.println(F("RTC invalid; motor locked"));
  loadSaved();
  memset(shown,0,32);showNames();pageSince=millis();lastFrame=millis()-250UL;
  startOld=digitalRead(START_PIN)==LOW;memOld=digitalRead(MEM_PIN)==LOW;stopArmed=digitalRead(STOP_PIN)==HIGH;
  Serial.println(hardwareOK?F("DoseMemory ready. Air only."):F("Check hardware. Motor locked."));
  if(savedValid){Serial.println(F("Previous saved operation:"));printSaved();}
  else Serial.println(F("No saved operation yet"));
}
void loop(){
  uint32_t now=millis();
  bool stop=digitalRead(STOP_PIN)==LOW;
  bool start=digitalRead(START_PIN)==LOW;
  bool mem=digitalRead(MEM_PIN)==LOW;

  // STOP has priority over both forward and reverse motor movement.
  // A short press stops drawing. Holding STOP for 3 seconds begins reverse.
  // Reverse continues only while STOP is held, subject to a travel safety cap.
  if(!stop){
    stopArmed=true;
    stopHeld=false;
    if(mode==DM_REVERSE){
      releaseMotor();mode=DM_STOPPED;
      Serial.println(F("Reverse stopped (STOP released)."));
    }
  } else if(stopArmed){
    if(!stopHeld){
      stopHeld=true;stopSince=now;memoryView=false;
      reverseThisHold=0;
      if(mode==DM_DRAWING){pauseDraw();reverseThisHold=MAX_REVERSE_PER_HOLD;}
    }
    if(hardwareOK && mode!=DM_DRAWING && mode!=DM_REVERSE && mode!=DM_PAUSED &&
       now-stopSince>=3000UL && reverseThisHold==0){
      mode=DM_REVERSE;lastStep=now;
      Serial.println(F("REVERSE: hold STOP; release to stop."));
    }
  }

  if(mode==DM_PAUSED && millis()-pausedAt>=PAUSE_MS)finishDraw(DM_COMPLETE);

  // START is a toggle-free run command: one press starts, STOP ends it.
  // TOTAL is retained as a protective travel limit (not an automatic dose).
  if(start && !startOld && !stop && hardwareOK &&
     mode!=DM_DRAWING && mode!=DM_REVERSE && steps<TOTAL){
    beginDraw();
  }
  startOld=start;

  if(mem && !memOld && mode!=DM_DRAWING && mode!=DM_REVERSE){
    memoryView=true;memorySince=now;printSaved();
  }
  memOld=mem;
  if(memoryView && now-memorySince>=5000UL)memoryView=false;

  if(hardwareOK && now-lastStep>=STEP_MS){
    if(mode==DM_DRAWING && !stop){
      lastStep=now;moveMotor(-1);steps++;
      if(targetCenti && (uint32_t)operationSteps()*500 >= (uint32_t)targetCenti*TOTAL){finishDraw(DM_COMPLETE);}
      else if(steps>=TOTAL){
        finishDraw(DM_COMPLETE);
        Serial.println(F("Forward safety limit reached. STOP required for reset/reverse."));
      }
    } else if(mode==DM_REVERSE && stop){
      if(reverseThisHold<MAX_REVERSE_PER_HOLD){
        lastStep=now;moveMotor(1);reverseThisHold++;
        // Estimated volume never goes below zero; beyond zero is uncalibrated.
        if(steps>0)steps--;
        if(operationBase>steps)operationBase=steps;
      } else {
        releaseMotor();mode=DM_STOPPED;
        // Prevent another reverse until the button has been released.
        Serial.println(F("Reverse safety limit reached. Release STOP."));
      }
    }
  }
  readSerial();
  if(now-lastTelemetry>=250 && Serial.availableForWrite()>=24){lastTelemetry=now;Serial.print(F("LIVE="));Serial.println(centiML(operationSteps()));reportState();}
  refreshLCD(now);
  static bool lcdTurn=false;
  lcdTurn=!lcdTurn;
  if(lcdTurn){if(!lcdOne())oledOne(now);}else oledOne(now);
#if defined(WIRE_HAS_TIMEOUT)
  if(Wire.getWireTimeoutFlag()){
    Wire.clearWireTimeoutFlag();if(hardwareOK)displayFault();
  }
#endif
  // DHT reads can block briefly; never sample during motion or the pause window.
  if ((mode==DM_READY || mode==DM_STOPPED || mode==DM_COMPLETE) &&
      !stop && !start && !mem && digitalRead(STOP_PIN)==HIGH &&
      digitalRead(START_PIN)==HIGH && !Serial.available() && used==0 &&
      millis()-lastEnvironment>=2500UL && Serial.availableForWrite()>=32) {
    lastEnvironment=millis();
    float h=environmentSensor.readHumidity();
    float t=environmentSensor.readTemperature();
    if (isnan(h)||isnan(t)) Serial.println(F("ENV=ERR"));
    else {Serial.print(F("ENV="));Serial.print(t,1);Serial.print(',');Serial.println(h,1);}
  }

}
