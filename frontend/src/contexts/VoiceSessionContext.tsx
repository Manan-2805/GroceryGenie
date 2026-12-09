import { useCallback, useEffect, useRef, useState } from 'react';

import { notifySessionExpired } from '../services/api';
import type { AssistantEvent } from '../services/assistant';

type Status =
  'idle' | 'connecting' | 'listening' | 'transcribing' | 'thinking' | 'speaking' | 'disconnected';

type VoiceCallbacks = {
  session: (id: string) => void;
  speech: (text: string) => void;
  event: (event: AssistantEvent) => void;
};

type VoiceConnection = {
  audio: AudioContext;
  stream: MediaStream | null;
  worklet: AudioWorkletNode | null;
  socket: WebSocket | null;
  sampleRate: number;
  audioTurn: number | null;
  turn: number;
  interrupting: boolean;
  muted: boolean;
  startupTimer: number;
  acceptInput: boolean;
  playbackComplete: boolean;
  audioEnd: number;
  sources: Set<AudioBufferSourceNode>;
};

type WireMessage =
  | AssistantEvent
  | ({
      type:
        | 'voice_error'
        | 'session_started'
        | 'audio_format'
        | 'playback_ended'
        | 'listening'
        | 'stop_playback'
        | 'partial_transcript'
        | 'status';
      text?: string;
      session_id?: string;
      sample_rate?: number;
      status?: Status;
    } & { turn_id?: number });

function stopAudio(connection: VoiceConnection) {
  connection.sources.forEach((source) => {
    source.onended = null;
    source.stop();
    source.disconnect();
  });
  connection.sources.clear();
  connection.audioEnd = 0;
  connection.audioTurn = null;
  connection.playbackComplete = false;
}

export function useVoiceSession(callbacks: VoiceCallbacks) {
  const latest = useRef(callbacks);
  latest.current = callbacks;
  const connectionRef = useRef<VoiceConnection | null>(null);
  const [status, setStatus] = useState<Status>('idle');
  const [error, setError] = useState('');
  const [muted, setMuted] = useState(false);

  const disconnect = useCallback((next: Status) => {
    const connection = connectionRef.current;
    connectionRef.current = null;
    if (connection) {
      stopAudio(connection);
      window.clearTimeout(connection.startupTimer);
      if (connection.worklet) {
        connection.worklet.port.onmessage = null;
        connection.worklet.port.close();
        connection.worklet.disconnect();
      }
      connection.stream?.getTracks().forEach((track) => track.stop());
      connection.socket?.close();
      void connection.audio.close().catch(() => undefined);
    }
    setMuted(false);
    setStatus(next);
  }, []);
  const endSession = useCallback(() => disconnect('idle'), [disconnect]);

  useEffect(() => endSession, [endSession]);

  const startSession = async (sessionId: string | null) => {
    if (connectionRef.current) return;
    setError('');
    setStatus('connecting');
    if (
      typeof navigator.mediaDevices?.getUserMedia !== 'function' ||
      typeof window.AudioContext !== 'function'
    ) {
      setError('Voice requires microphone access in a secure browser context.');
      setStatus('idle');
      return;
    }
    let audio: AudioContext;
    try {
      audio = new AudioContext({ sampleRate: 16000 });
    } catch {
      setError('This browser could not initialize microphone audio.');
      setStatus('idle');
      return;
    }
    const connection: VoiceConnection = {
      audio,
      stream: null,
      worklet: null,
      socket: null,
      sampleRate: 16000,
      audioTurn: null,
      turn: 0,
      interrupting: false,
      muted: false,
      startupTimer: 0,
      acceptInput: false,
      playbackComplete: false,
      audioEnd: 0,
      sources: new Set(),
    };
    connectionRef.current = connection;
    const current = () => connectionRef.current === connection;
    try {
      connection.startupTimer = window.setTimeout(() => {
        if (!current()) return;
        setError('Voice setup timed out. Check microphone permissions and try again.');
        disconnect('disconnected');
      }, 20_000);
      const resumed = connection.audio.resume().then(
        () => true,
        () => false
      );
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      });
      if (!current()) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      connection.stream = stream;
      if (!(await resumed)) throw new Error('Audio context could not start');
      if (!current()) return;
      await connection.audio.audioWorklet.addModule('/voice-capture.js');
      if (!current()) return;
      const input = connection.audio.createMediaStreamSource(stream);
      const worklet = new AudioWorkletNode(connection.audio, 'voice-capture');
      connection.worklet = worklet;
      input.connect(worklet);
      worklet.connect(connection.audio.destination);
      const url = new URL('/api/v1/ws/voice', window.location.href);
      url.protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      if (sessionId !== null) url.searchParams.set('session_id', sessionId);
      const socket = new WebSocket(url);
      socket.binaryType = 'arraybuffer';
      connection.socket = socket;
      worklet.port.onmessage = ({ data }: MessageEvent<ArrayBuffer>) => {
        if (
          current() &&
          connection.acceptInput &&
          !connection.muted &&
          socket.readyState === WebSocket.OPEN &&
          socket.bufferedAmount < 32768
        ) {
          const packet = new Uint8Array(data.byteLength + 4);
          new DataView(packet.buffer).setUint32(0, connection.turn, true);
          packet.set(new Uint8Array(data), 4);
          socket.send(packet);
        }
      };
      const resumeListening = () => {
        if (
          !current() ||
          !connection.playbackComplete ||
          connection.sources.size > 0 ||
          socket.readyState !== WebSocket.OPEN
        )
          return;
        connection.playbackComplete = false;
        socket.send(JSON.stringify({ type: 'playback_complete', turn_id: connection.turn }));
      };
      socket.onmessage = ({ data }: MessageEvent<unknown>) => {
        if (!current()) return;
        if (data instanceof ArrayBuffer) {
          if (
            connection.interrupting ||
            connection.audioTurn !== connection.turn ||
            data.byteLength > 8196 ||
            data.byteLength <= 4 ||
            data.byteLength % 2 !== 0 ||
            new DataView(data).getUint32(0, true) !== connection.turn
          )
            return;
          if (connection.audioEnd - connection.audio.currentTime > 3) {
            setError('Audio playback could not keep up. Start the voice session again.');
            disconnect('disconnected');
            return;
          }
          const pcm = new Int16Array(data, 4);
          const buffer = connection.audio.createBuffer(1, pcm.length, connection.sampleRate);
          buffer.getChannelData(0).set(Float32Array.from(pcm, (sample) => sample / 32768));
          const playback = connection.audio.createBufferSource();
          playback.buffer = buffer;
          playback.connect(connection.audio.destination);
          const start =
            connection.audioEnd > connection.audio.currentTime
              ? connection.audioEnd
              : connection.audio.currentTime + 0.035;
          connection.audioEnd = start + buffer.duration;
          connection.sources.add(playback);
          playback.onended = () => {
            playback.disconnect();
            connection.sources.delete(playback);
            resumeListening();
          };
          playback.start(start);
          setStatus('speaking');
          return;
        }
        if (typeof data !== 'string') return;
        let frame: WireMessage & { turn_id: number };
        try {
          frame = JSON.parse(data) as typeof frame;
        } catch {
          return;
        }
        if (
          !Number.isSafeInteger(frame.turn_id) ||
          frame.turn_id < connection.turn ||
          (connection.interrupting &&
            frame.type !== 'stop_playback' &&
            frame.type !== 'voice_error')
        )
          return;
        connection.turn = frame.turn_id;
        switch (frame.type) {
          case 'session_started':
            if (typeof frame.session_id === 'string') latest.current.session(frame.session_id);
            break;
          case 'status':
            connection.acceptInput = false;
            if (frame.status !== undefined) setStatus(frame.status);
            break;
          case 'partial_transcript':
            if (typeof frame.text === 'string' && frame.text.length > 0)
              latest.current.speech(frame.text);
            break;
          case 'response':
          case 'permission_request':
            latest.current.event(frame);
            break;
          case 'audio_format':
            if (
              typeof frame.sample_rate === 'number' &&
              frame.sample_rate >= 8000 &&
              frame.sample_rate <= 48000
            ) {
              connection.sampleRate = frame.sample_rate;
              connection.audioTurn = frame.turn_id;
            }
            break;
          case 'playback_ended':
            connection.playbackComplete = true;
            resumeListening();
            break;
          case 'stop_playback':
          case 'listening':
            window.clearTimeout(connection.startupTimer);
            if (frame.type === 'stop_playback') {
              stopAudio(connection);
              connection.interrupting = false;
            }
            connection.acceptInput = true;
            setStatus('listening');
            break;
          case 'voice_error':
            if (frame.text?.startsWith('Your session expired.') === true) notifySessionExpired();
            setError(frame.text ?? 'Voice is unavailable. Continue in Text Mode.');
            disconnect('disconnected');
            break;
        }
      };
      socket.onclose = () => {
        if (!current()) return;
        setError('Voice ended. Start it again or continue in Text Mode.');
        disconnect('disconnected');
      };
    } catch {
      if (current()) {
        setError('Microphone or audio setup failed. Check browser permissions or use Text Mode.');
        endSession();
      }
    }
  };

  function send(frame: object, interruption = false) {
    const connection = connectionRef.current;
    if (connection?.socket?.readyState !== WebSocket.OPEN) return;
    if (interruption) {
      if (connection.interrupting) return;
      connection.interrupting = true;
      connection.acceptInput = false;
      stopAudio(connection);
    } else if (!connection.acceptInput) return;
    connection.acceptInput = false;
    connection.socket.send(JSON.stringify({ ...frame, turn_id: connection.turn }));
  }

  return {
    status,
    error,
    startSession,
    endSession,
    muted,
    toggleMute: () => {
      const connection = connectionRef.current;
      if (!connection?.stream) return;
      connection.muted = !connection.muted;
      for (const track of connection.stream.getAudioTracks()) track.enabled = !connection.muted;
      setMuted(connection.muted);
    },
    interrupt: () => send({ type: 'interrupt' }, true),
    choose: (text: string) => send({ type: 'option_response', selected: text }),
    confirm: (id: string, approved: boolean) =>
      send({ type: 'permission_response', confirmation_id: id, approved }),
  };
}
