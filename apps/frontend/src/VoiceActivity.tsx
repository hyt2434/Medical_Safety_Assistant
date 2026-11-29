import { useEffect, useState } from "react";

/** Displays microphone energy, not speech-recognition progress. */
export function VoiceActivity({ stream }: { stream: MediaStream | null }) {
  const [levels, setLevels] = useState<number[]>(Array(48).fill(0));
  const [available, setAvailable] = useState(true);
  useEffect(() => {
    if (!stream) return;
    let context: AudioContext | undefined;
    let source: MediaStreamAudioSourceNode | undefined;
    let interval: ReturnType<typeof setInterval> | undefined;
    let disposed = false;
    try {
      context = new AudioContext();
      const analyser = context.createAnalyser();
      analyser.fftSize = 1024;
      source = context.createMediaStreamSource(stream);
      source.connect(analyser);
      const samples = new Float32Array(analyser.fftSize);
      void context.resume().catch(() => { if (!disposed) setAvailable(false); });
      interval = setInterval(() => {
        analyser.getFloatTimeDomainData(samples);
        const rms = Math.sqrt(samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length);
        setLevels(previous => [...previous.slice(1), Math.min(1, rms * 8)]);
      }, 100);
    } catch { setAvailable(false); }
    return () => {
      disposed = true;
      clearInterval(interval);
      source?.disconnect();
      if (context && context.state !== "closed") void context.close().catch(() => {});
    };
  }, [stream]);
  return <div className="voice-activity">
    <div className="voice-wave" aria-hidden="true">{levels.map((level, index) => <span key={index} style={{ height: `${2 + level * 30}px` }} />)}</div>
    <small>{available ? "Sóng chuyển động khi micro nhận tiếng" : "Đang thu âm · Không hiển thị được sóng âm"}</small>
  </div>;
}
