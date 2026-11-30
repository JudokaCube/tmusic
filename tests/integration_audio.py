"""Verify isolation with two tones on a temporary, inaudible PulseAudio sink."""
import os
import select
import subprocess
import tempfile
import time
import wave
from pathlib import Path
import numpy as np
from tmusic import visualizer, config
from tmusic.player import MPV


def run():
    name='tmusic_test_'+str(os.getpid())
    module=subprocess.check_output(['pactl','load-module','module-null-sink','sink_name='+name],text=True).strip()
    processes=[]
    engine=None
    previous_sink=os.environ.get('PULSE_SINK')
    os.environ['PULSE_SINK']=name
    try:
        with tempfile.TemporaryDirectory() as folder:
            for frequency in (440,1500):
                path=Path(folder)/f'{frequency}.wav'
                data=(np.sin(np.arange(48000*15)*2*np.pi*frequency/48000)*9000).astype('<i2')
                with wave.open(str(path),'wb') as audio:
                    audio.setnchannels(2);audio.setsampwidth(2);audio.setframerate(48000)
                    audio.writeframes(np.repeat(data[:,None],2,axis=1).tobytes())
                if frequency==440:
                    engine=MPV(dict(config.DEFAULTS))
                    engine.load({'url':str(path)})
                    processes.append(engine.process)
                else:
                    processes.append(subprocess.Popen(['paplay','--device='+name,str(path)],stderr=subprocess.DEVNULL))
            target=None
            for _ in range(30):
                target=visualizer.resolve_stream({'_viz_pid':processes[0].pid})
                if target: break
                time.sleep(.1)
            assert target,'Player stream was not found'
            recorder=subprocess.Popen(visualizer.capture_command({'_viz_stream':target}),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            processes.append(recorder)
            payload=b'';deadline=time.monotonic()+4
            while len(payload)<48000*4 and time.monotonic()<deadline:
                if select.select([recorder.stdout],[],[],.1)[0]: payload+=os.read(recorder.stdout.fileno(),65536)
            assert len(payload)>48000,'No captured audio'
            samples=np.frombuffer(payload[:len(payload)//4*4],dtype='<i2').reshape(-1,2)[:,0]
            spectrum=np.abs(np.fft.rfft(samples*np.hanning(len(samples))))
            frequencies=np.fft.rfftfreq(len(samples),1/48000)
            energy=lambda hz:float(spectrum[np.abs(frequencies-hz)<15].max())
            assert energy(440)>100*max(1,energy(1500)), 'Unrelated audio leaked into capture'
            processes[0].terminate();processes[0].wait(timeout=2)
            time.sleep(.2)
            assert visualizer.resolve_stream({'_viz_pid':processes[0].pid}) is None
            print('Player tone isolated from simultaneous unrelated audio; no fallback after player exits')
    finally:
        if engine: engine.close()
        if previous_sink is None: os.environ.pop('PULSE_SINK',None)
        else: os.environ['PULSE_SINK']=previous_sink
        for process in processes:
            if process.poll() is None:
                process.terminate()
                try: process.wait(timeout=2)
                except subprocess.TimeoutExpired: process.kill();process.wait()
        subprocess.run(['pactl','unload-module',module],check=True)


if __name__=='__main__': run()
