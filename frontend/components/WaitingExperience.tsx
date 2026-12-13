"use client";

import { useEffect, useRef, useState } from "react";
import { Music, Volume2, VolumeX } from "lucide-react";

interface Props {
  active: boolean;
  label?: string;
}

const MESSAGES = [
  "Connecting to live job boards in parallel…",
  "If one provider is slow, healthy sources keep running seamlessly…",
  "Deduplicating postings across providers…",
  "Normalizing salaries, currencies, and skill synonyms…",
  "Evaluating hiring outlook and confidence tags…",
  "Polishing your evidence-backed Talent Market Brief…",
];

const BAR_DELAYS = ["0ms", "140ms", "280ms", "420ms", "240ms", "120ms", "340ms"];
const PENTATONIC_HZ = [261.63, 293.66, 329.63, 392.0, 440.0, 523.25];

export function WaitingExperience({ active, label }: Props) {
  const [msgIndex, setMsgIndex] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const [soundOn, setSoundOn] = useState(false);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const chimeTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (!active) {
      setElapsed(0);
      setMsgIndex(0);
      return;
    }
    const secTimer = setInterval(() => setElapsed((s) => s + 1), 1000);
    const msgTimer = setInterval(
      () => setMsgIndex((i) => (i + 1) % MESSAGES.length),
      3500
    );
    return () => {
      clearInterval(secTimer);
      clearInterval(msgTimer);
    };
  }, [active]);

  useEffect(() => {
    const stopAudio = () => {
      if (chimeTimerRef.current) {
        clearInterval(chimeTimerRef.current);
        chimeTimerRef.current = null;
      }
      if (audioCtxRef.current) {
        audioCtxRef.current.close().catch(() => {});
        audioCtxRef.current = null;
      }
    };

    if (!active || !soundOn) {
      stopAudio();
      return;
    }

    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext })
        .webkitAudioContext;
    if (!AudioCtx) return;

    const ctx = new AudioCtx();
    audioCtxRef.current = ctx;
    let step = 0;

    const playNote = () => {
      if (ctx.state === "suspended") ctx.resume().catch(() => {});
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = PENTATONIC_HZ[step % PENTATONIC_HZ.length];
      step += 1;

      const now = ctx.currentTime;
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.exponentialRampToValueAtTime(0.035, now + 0.08);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 1.1);

      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 1.15);
    };

    playNote();
    chimeTimerRef.current = setInterval(playNote, 1300);

    return stopAudio;
  }, [active, soundOn]);

  if (!active) return null;

  const mins = String(Math.floor(elapsed / 60)).padStart(2, "0");
  const secs = String(elapsed % 60).padStart(2, "0");

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-900/45 p-4 backdrop-blur-sm">
      <div className="w-full max-w-md rounded-2xl border border-indigo-100 bg-white p-8 text-center shadow-2xl">
        {/* Musical equalizer animation */}
        <div className="relative mx-auto flex h-24 w-24 items-center justify-center">
          <span className="absolute inset-0 animate-ping rounded-full bg-brand-100 opacity-50" />
          <div className="relative flex h-20 w-20 items-end justify-center gap-1.5 rounded-full bg-gradient-to-br from-brand-600 to-indigo-500 p-4 shadow-lg">
            {BAR_DELAYS.map((delay, idx) => (
              <span
                key={idx}
                className="eq-bar w-1.5 rounded-full bg-white"
                style={{
                  height: `${idx % 2 === 0 ? 78 : 56}%`,
                  animationDelay: delay,
                }}
              />
            ))}
          </div>
        </div>

        <div className="mt-5 inline-flex items-center gap-1.5 rounded-full bg-brand-50 px-3 py-1 text-[11px] font-semibold text-brand-700">
          <Music className="h-3.5 w-3.5" />
          {label || "Scouting Market Intelligence"} · {mins}:{secs}
        </div>

        <p className="mt-3 min-h-[2.5rem] text-sm font-medium text-navy-900 transition-opacity">
          {MESSAGES[msgIndex]}
        </p>
        <p className="mt-1 text-xs text-slate-500">
          Live searches typically take 10–35 seconds. Please stay on this page.
        </p>

        <button
          type="button"
          onClick={() => setSoundOn((v) => !v)}
          className={`mt-5 inline-flex items-center gap-1.5 rounded-full border px-4 py-1.5 text-xs font-medium transition ${
            soundOn
              ? "border-brand-600 bg-brand-600 text-white"
              : "border-slate-200 bg-slate-50 text-slate-700 hover:border-brand-400"
          }`}
        >
          {soundOn ? (
            <>
              <Volume2 className="h-3.5 w-3.5" /> Calm Chime On
            </>
          ) : (
            <>
              <VolumeX className="h-3.5 w-3.5" /> Play Calm Chime
            </>
          )}
        </button>
      </div>
    </div>
  );
}
