#!/bin/bash
# survey.sh IMAGE...: flash each image with no hands (BugHopper CBUS0 = forced USB boot, CBUS2 = power cycle), test, record.
V=<scratch>/ftdi; F=<scratch>/flasher; SP=<scratch>/work; S=2707241677; PY=$V/venv/bin/python; RES=$HOME/edge-efficiency-lab-trials/2707241677/image-survey; mkdir -p $RES
edl(){ ioreg -p IOUSB -l -w 0 | grep -c QUSB_BULK; }
adbup(){ adb devices | grep -c "$S.*device"; }
waitfor(){ n=0; until [ "$($1)" != 0 ] || [ $n -ge $2 ]; do sleep 3; n=$((n+1)); done; [ "$($1)" != 0 ]; }
log(){ echo "$(date -u +%T) $*" | tee -a $RES/survey.log; }
for IMG in "$@"; do
  D=$RES/$IMG; mkdir -p $D; log "=== $IMG"
  A=$F/arduino-unoq-debian-image-$IMG.tar.zst
  [ -s $A ] || (cd $F && ./arduino-flasher-cli download unoq --version $IMG > $D/download.log 2>&1)
  [ -s $A ] || { log "$IMG download failed"; continue; }
  nohup python3 -I $SP/conlog.py /dev/cu.usbserial-DP040T7C $D/console.ndjson 900 > $D/conlog.err 2>&1 &
  CL=$!
  $PY $V/cbus.py set 1 >/dev/null; $PY $V/cbus.py set 5 >/dev/null; sleep 1.5; $PY $V/cbus.py set 1 >/dev/null
  if ! waitfor edl 20; then log "$IMG no EDL"; $PY $V/cbus.py release >/dev/null; kill $CL; continue; fi
  (cd $F && ./arduino-flasher-cli flash unoq $A --preserve-user -y > $D/flash.log 2>&1); FR=$?
  log "$IMG flash rc=$FR $(tr '\r' '\n' < $D/flash.log | grep -v '^$' | tail -1 | cut -c1-110)"
  $PY $V/cbus.py release >/dev/null; sleep 1; $PY $V/cbus.py pulse 2 1500 >/dev/null
  if [ $FR -ne 0 ]; then kill $CL; continue; fi
  if ! waitfor adbup 80; then log "$IMG did not come up on adb in 240 s"; kill $CL; continue; fi
  sleep 15
  adb -s $S shell "passwd -S arduino 2>/dev/null | grep -q ' NP ' && printf '%s\n%s\n%s\n' "$UNOQ_SUDO" "$UNOQ_SUDO" "$UNOQ_SUDO" | passwd >/dev/null 2>&1; passwd -S arduino" > $D/passwd.txt 2>&1
  adb -s $S push $V/survey-board.sh /home/arduino/eel-trials/survey-board.sh >/dev/null 2>&1
  O=/home/arduino/eel-trials/survey-$IMG-$(date -u +%H%M%S)
  adb -s $S shell "echo "$UNOQ_SUDO" | sudo -S -p '' systemd-run --collect sh /home/arduino/eel-trials/survey-board.sh $O" > $D/start.txt 2>&1
  sleep 75
  $PY $V/cbus.py pulse 2 1500 >/dev/null
  if ! waitfor adbup 80; then log "$IMG did not return after tests"; kill $CL; continue; fi
  sleep 8; adb -s $S pull $O/. $D/ >/dev/null 2>&1; kill $CL 2>/dev/null
  log "$IMG $(grep -E '^BUILD_ID|^kernel=|^cpuidle_driver|^mem_sleep' $D/info.txt | tr '\n' ' ')"
  log "$IMG s2idle: $(python3 -I -c "import json,sys; v=json.loads(open(sys.argv[1]).read().strip().splitlines()[-1]); print('pass',v['pass'],'susp',round(v.get('estimated_suspended_s') or 0,2),'failed',[k for k,x in v['checks'].items() if not x])" $D/s2idle.verdict.json 2>&1 | tail -1)"
  log "$IMG deep: $(grep -E 'write rc|boottime_elapsed|after success|write error' $D/deep.txt | tr '\n' ' ')"
done
log "SURVEY DONE"
