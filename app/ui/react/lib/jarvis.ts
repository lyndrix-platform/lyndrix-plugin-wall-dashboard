// Jarvis on the wall tablet: a thin audio satellite.
//
// The tablet streams its microphone to a Jarvis client process that runs for
// this tablet elsewhere, and plays what comes back. Protocol v0 (agreed with
// the jarvis-voice side):
//
//   tablet → server  {"type":"hello","proto":0,"client":…,"token":…,"sample_rate":16000}
//                    binary: PCM16 LE mono 16 kHz, 20 ms per frame (640 bytes) — also while playing
//                    {"type":"playback_done","id":…}   once a play really finished on the speaker
//                    {"type":"mute","on":true|false}
//                    {"type":"pong"}
//   server → tablet  {"type":"state","state":"idle|listening|recording|thinking|speaking|muted|error","detail":…}
//                    {"type":"turn","question":…,"answer":…,"speaker":…}   shown, never stored
//                    {"type":"play_start","id":…,"sample_rate":…,"channels":1,"format":"pcm16le"}
//                    binary audio, then {"type":"play_end","id":…}; {"type":"stop"} cuts it off
//                    {"type":"ping"} every 15 s
//   close codes      4400 bad proto/rate · 4401 token refused · 4409 replaced by a newer connection
//                    for this tablet — none of the three is retried automatically.
//
// The token comes from `POST /jarvis/session` and goes only into `hello`,
// never into the URL. Everything here runs outside React; the card reads a
// small store and re-renders only when the visible state changes.
//
// CPU budget (Kirin 659 / Unisoc T618): one AudioContext for capture and
// playback; the AudioWorklet averages down to 16 kHz on the audio thread and
// hands 20 ms frames to the main thread, which only forwards them.
import * as React from 'react'
import { api } from './api'
import { ValueStore } from './store'

export type JarvisPhase =
  | 'off' | 'connecting' | 'idle' | 'listening' | 'recording' | 'thinking' | 'speaking' | 'muted' | 'error'

export interface JarvisTurn { question: string; answer: string; speaker: string | null; at: number }

export interface JarvisView {
  phase: JarvisPhase
  /** Why the card is off or in error (`not_configured`, `auth`, `superseded`, `mic_denied`, …). */
  reason: string | null
  /** Free text the server attached to an error state. */
  detail: string | null
  muted: boolean
  /** `listening` with `detail: followup`: the window for a follow-up question after an answer. */
  followup: boolean
  /** The browser holds audio back until someone touches the screen. */
  needsTap: boolean
  turn: JarvisTurn | null
}

const OFF: JarvisView = { phase: 'off', reason: null, detail: null, muted: false, followup: false, needsTap: false, turn: null }
export const jarvisView = new ValueStore<JarvisView>(OFF)
const patch = (change: Partial<JarvisView>) => {
  const current = jarvisView.get()
  const keys = Object.keys(change) as (keyof JarvisView)[]
  if (keys.every((key) => Object.is(current[key], change[key]))) return
  jarvisView.set({ ...current, ...change })
}

const MUTE_KEY = 'wall_dashboard_jarvis_muted'
const TARGET_RATE = 16000
const BACKOFF_MS = [1000, 2000, 5000, 10000, 30000]
const SILENCE_MS = 45000
// Settings may be filled in later: an unconfigured tablet asks again this often.
const SESSION_RECHECK_MS = 5 * 60 * 1000
// The first chunk of a play starts this far ahead, so the next chunk is there in time.
const PLAY_LEAD_S = 0.08
const NO_RETRY = new Map([[4400, 'proto'], [4401, 'auth'], [4409, 'superseded']])
const SERVER_STATES = new Set(['idle', 'listening', 'recording', 'thinking', 'speaking', 'muted', 'error'])

// Runs on the audio thread. Averages every input sample that falls into one
// output sample (a box low-pass plus decimation — enough for speech
// recognition), converts to PCM16 and posts 320 samples (20 ms) at a time.
const WORKLET = `
class WdPcmTap extends AudioWorkletProcessor {
  constructor() {
    super()
    this.ratio = sampleRate / ${TARGET_RATE}
    this.frame = new Int16Array(320)
    this.fill = 0
    this.pos = 0
    this.acc = 0
    this.n = 0
    this.active = true
    this.port.onmessage = (event) => { this.active = !!event.data.active }
  }
  push(value) {
    const v = value < -1 ? -1 : value > 1 ? 1 : value
    this.frame[this.fill++] = v < 0 ? v * 0x8000 : v * 0x7fff
    if (this.fill === 320) {
      this.port.postMessage(this.frame.buffer, [this.frame.buffer])
      this.frame = new Int16Array(320)
      this.fill = 0
    }
  }
  process(inputs) {
    const channel = inputs[0] && inputs[0][0]
    if (!channel || !this.active) return true
    if (this.ratio <= 1) {
      for (let i = 0; i < channel.length; i++) this.push(channel[i])
      return true
    }
    for (let i = 0; i < channel.length; i++) {
      this.acc += channel[i]
      this.n++
      this.pos += 1
      if (this.pos >= this.ratio) {
        this.pos -= this.ratio
        this.push(this.acc / this.n)
        this.acc = 0
        this.n = 0
      }
    }
    return true
  }
}
registerProcessor('wd-pcm-tap', WdPcmTap)
`

interface Play {
  id: string
  rate: number
  sources: Set<AudioBufferSourceNode>
  ended: boolean
  carry: number | null
  guard?: number
}

export class JarvisClient {
  private ws: WebSocket | null = null
  private session: Extract<Awaited<ReturnType<typeof api.jarvisSession>>, { configured: true }> | null = null
  private stopped = false
  private attempt = 0
  private retryTimer: number | undefined
  private recheckTimer: number | undefined
  private watchdog: number | undefined
  private lastMessage = 0
  private refusedToken: string | null = null

  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private tap: AudioWorkletNode | null = null
  private sink: GainNode | null = null
  private source: MediaStreamAudioSourceNode | null = null

  private plays = new Map<string, Play>()
  private receiving: Play | null = null
  private tail = 0

  constructor(private readonly client: string) {}

  start() {
    this.stopped = false
    // A tablet muted by hand stays muted across a reload of the kiosk browser.
    patch({ muted: readMuted() })
    document.addEventListener('pointerdown', this.unlock, true)
    void this.begin()
  }

  stop() {
    this.stopped = true
    document.removeEventListener('pointerdown', this.unlock, true)
    window.clearTimeout(this.retryTimer)
    window.clearTimeout(this.recheckTimer)
    window.clearInterval(this.watchdog)
    this.closeSocket(1000)
    this.releaseMic()
    this.stopAllPlays(false)
    void this.ctx?.close()
    this.ctx = null
    jarvisView.set(OFF)
  }

  /** The card's button after an error that is not retried on its own. */
  reconnect() {
    if (this.stopped) return
    this.refusedToken = null
    this.attempt = 0
    window.clearTimeout(this.retryTimer)
    this.closeSocket(1000)
    void this.begin()
  }

  setMuted(muted: boolean) {
    patch({ muted })
    try {
      if (muted) localStorage.setItem(MUTE_KEY, '1')
      else localStorage.removeItem(MUTE_KEY)
    } catch {
      // private mode or full storage: the mute holds until the next reload
    }
    this.tap?.port.postMessage({ active: !muted })
    this.stream?.getAudioTracks().forEach((track) => (track.enabled = !muted))
    this.send({ type: 'mute', on: muted })
  }

  // ── Session and socket ────────────────────────────────────────────────────

  private async begin() {
    window.clearTimeout(this.recheckTimer)
    let session
    try {
      session = await api.jarvisSession(this.client)
    } catch {
      if (!this.stopped) this.scheduleRetry('network')
      return
    }
    if (this.stopped) return
    if (!session.configured) {
      this.session = null
      patch({ phase: 'off', reason: session.reason, detail: null })
      this.recheckTimer = window.setTimeout(() => void this.begin(), SESSION_RECHECK_MS)
      return
    }
    // A refused token is not tried again until the settings hold a new one.
    if (this.refusedToken && session.token === this.refusedToken) {
      this.recheckTimer = window.setTimeout(() => void this.begin(), SESSION_RECHECK_MS)
      return
    }
    this.refusedToken = null
    this.session = session
    this.open()
  }

  private open() {
    const session = this.session!
    patch({ phase: 'connecting', reason: null, detail: null })
    let ws: WebSocket
    try {
      ws = new WebSocket(session.url)
    } catch {
      this.scheduleRetry('network')
      return
    }
    ws.binaryType = 'arraybuffer'
    this.ws = ws
    ws.onopen = () => {
      if (this.ws !== ws) return
      this.attempt = 0
      this.lastMessage = Date.now()
      ws.send(JSON.stringify({
        type: 'hello', proto: session.proto, client: session.client, token: session.token, sample_rate: TARGET_RATE,
      }))
      patch({ phase: 'listening', followup: false })
      if (this.ws === ws && jarvisView.get().muted) this.send({ type: 'mute', on: true })
      void this.startMic()
      window.clearInterval(this.watchdog)
      this.watchdog = window.setInterval(() => {
        if (this.ws === ws && Date.now() - this.lastMessage > SILENCE_MS) ws.close(4000, 'silent')
      }, 5000)
    }
    ws.onmessage = (event) => {
      if (this.ws !== ws) return
      this.lastMessage = Date.now()
      if (typeof event.data === 'string') this.onText(event.data)
      else this.onAudio(event.data as ArrayBuffer)
    }
    ws.onclose = (event) => {
      if (this.ws !== ws) return
      this.ws = null
      window.clearInterval(this.watchdog)
      this.releaseMic()
      this.stopAllPlays(false)
      if (this.stopped) return
      const refused = NO_RETRY.get(event.code)
      if (refused) {
        if (refused === 'auth') this.refusedToken = session.token
        patch({ phase: 'error', reason: refused, detail: null })
        // Settings may change in the meantime; a new token is picked up then.
        if (refused === 'auth') this.recheckTimer = window.setTimeout(() => void this.begin(), SESSION_RECHECK_MS)
        return
      }
      this.scheduleRetry('network')
    }
  }

  private scheduleRetry(reason: string) {
    const delay = BACKOFF_MS[Math.min(this.attempt, BACKOFF_MS.length - 1)]
    this.attempt += 1
    patch({ phase: 'connecting', reason, detail: null })
    window.clearTimeout(this.retryTimer)
    this.retryTimer = window.setTimeout(() => void this.begin(), delay)
  }

  private closeSocket(code: number) {
    const ws = this.ws
    this.ws = null
    window.clearInterval(this.watchdog)
    if (ws && ws.readyState <= WebSocket.OPEN) ws.close(code)
  }

  private send(message: Record<string, unknown>) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(message))
  }

  private onText(text: string) {
    let message: Record<string, unknown>
    try {
      message = JSON.parse(text)
    } catch {
      return
    }
    switch (message.type) {
      case 'ping':
        this.send({ type: 'pong' })
        break
      case 'state': {
        const state = String(message.state)
        if (!SERVER_STATES.has(state)) break
        const detail = typeof message.detail === 'string' && message.detail ? message.detail.slice(0, 120) : null
        patch({
          phase: state as JarvisPhase,
          reason: state === 'error' ? 'server' : null,
          detail: state === 'error' ? detail : null,
          followup: state === 'listening' && detail === 'followup',
        })
        break
      }
      case 'turn':
        patch({
          turn: {
            question: String(message.question ?? '').slice(0, 300),
            answer: String(message.answer ?? '').slice(0, 600),
            speaker: typeof message.speaker === 'string' && message.speaker ? message.speaker.slice(0, 40) : null,
            at: Date.now(),
          },
        })
        break
      case 'play_start':
        this.beginPlay(String(message.id ?? ''), Number(message.sample_rate) || 22050)
        break
      case 'play_end':
        this.endPlay(String(message.id ?? ''))
        break
      case 'stop':
        this.stopAllPlays(true)
        break
    }
  }

  // ── Microphone ────────────────────────────────────────────────────────────

  private async audio(): Promise<AudioContext> {
    if (!this.ctx) {
      this.ctx = new AudioContext({ latencyHint: 'interactive' })
      const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }))
      try {
        await this.ctx.audioWorklet.addModule(url)
      } finally {
        URL.revokeObjectURL(url)
      }
    }
    if (this.ctx.state !== 'running') {
      await this.ctx.resume().catch(() => undefined)
    }
    patch({ needsTap: this.ctx.state !== 'running' })
    return this.ctx
  }

  // A tap anywhere lets the browser start audio it held back.
  private unlock = () => {
    if (this.ctx && this.ctx.state !== 'running') {
      void this.ctx.resume().then(() => patch({ needsTap: this.ctx?.state !== 'running' }))
    }
  }

  private async startMic() {
    if (this.stream) return
    let ctx: AudioContext
    let stream: MediaStream
    try {
      ctx = await this.audio()
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
        video: false,
      })
    } catch (err) {
      const denied = err instanceof DOMException && (err.name === 'NotAllowedError' || err.name === 'SecurityError')
      // Without a microphone the satellite is useless: drop the socket (no
      // retry) so the error stays visible until someone taps "reconnect".
      this.closeSocket(1000)
      patch({ phase: 'error', reason: denied ? 'mic_denied' : 'mic_failed', detail: null })
      return
    }
    if (!this.ws || this.stopped) {
      stream.getTracks().forEach((track) => track.stop())
      return
    }
    const muted = jarvisView.get().muted
    stream.getAudioTracks().forEach((track) => (track.enabled = !muted))
    const source = ctx.createMediaStreamSource(stream)
    const tap = new AudioWorkletNode(ctx, 'wd-pcm-tap', { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1 })
    tap.port.postMessage({ active: !muted })
    tap.port.onmessage = (event: MessageEvent<ArrayBuffer>) => {
      if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(event.data)
    }
    // A silent path to the output keeps the node rendering on every engine.
    const sink = ctx.createGain()
    sink.gain.value = 0
    source.connect(tap)
    tap.connect(sink)
    sink.connect(ctx.destination)
    this.stream = stream
    this.source = source
    this.tap = tap
    this.sink = sink
  }

  private releaseMic() {
    this.tap?.port.close()
    this.source?.disconnect()
    this.tap?.disconnect()
    this.sink?.disconnect()
    this.stream?.getTracks().forEach((track) => track.stop())
    this.stream = null
    this.source = null
    this.tap = null
    this.sink = null
  }

  // ── Playback ──────────────────────────────────────────────────────────────

  private beginPlay(id: string, rate: number) {
    if (!id) return
    const play: Play = { id, rate: Math.min(96000, Math.max(8000, rate)), sources: new Set(), ended: false, carry: null }
    this.plays.set(id, play)
    this.receiving = play
  }

  private onAudio(data: ArrayBuffer) {
    const play = this.receiving
    const ctx = this.ctx
    if (!play || !ctx || data.byteLength === 0) return
    // Frames may split a sample; keep the odd byte for the next frame.
    let bytes = new Uint8Array(data)
    if (play.carry !== null) {
      const joined = new Uint8Array(bytes.length + 1)
      joined[0] = play.carry
      joined.set(bytes, 1)
      bytes = joined
      play.carry = null
    }
    if (bytes.length % 2) {
      play.carry = bytes[bytes.length - 1]
      bytes = bytes.subarray(0, bytes.length - 1)
    }
    const count = bytes.length / 2
    if (!count) return
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length)
    const buffer = ctx.createBuffer(1, count, play.rate)
    const out = buffer.getChannelData(0)
    for (let i = 0; i < count; i++) out[i] = view.getInt16(i * 2, true) / 0x8000
    const node = ctx.createBufferSource()
    node.buffer = buffer
    node.connect(ctx.destination)
    const at = Math.max(ctx.currentTime + PLAY_LEAD_S, this.tail)
    node.start(at)
    this.tail = at + buffer.duration
    play.sources.add(node)
    node.onended = () => {
      play.sources.delete(node)
      node.disconnect()
      if (play.ended && play.sources.size === 0) this.finishPlay(play)
    }
  }

  private endPlay(id: string) {
    const play = this.plays.get(id)
    if (!play) return
    play.ended = true
    if (this.receiving === play) this.receiving = null
    const ctx = this.ctx
    if (play.sources.size === 0 || !ctx || ctx.state !== 'running') {
      // Nothing (audible) left to wait for — a held-back context never ends its sources.
      this.finishPlay(play)
      return
    }
    // Belt and braces: report the end even if an `ended` event goes missing.
    const remaining = Math.max(0, this.tail - ctx.currentTime)
    play.guard = window.setTimeout(() => this.finishPlay(play), (remaining + 1.5) * 1000)
  }

  private finishPlay(play: Play) {
    if (!this.plays.has(play.id)) return
    this.plays.delete(play.id)
    window.clearTimeout(play.guard)
    this.send({ type: 'playback_done', id: play.id })
  }

  /** `stop` from the server (barge-in, stop word) or a lost socket. */
  private stopAllPlays(report: boolean) {
    for (const play of [...this.plays.values()]) {
      for (const node of play.sources) {
        node.onended = null
        try {
          node.stop()
        } catch {
          // already stopped
        }
        node.disconnect()
      }
      play.sources.clear()
      window.clearTimeout(play.guard)
      if (report) this.send({ type: 'playback_done', id: play.id })
    }
    this.plays.clear()
    this.receiving = null
    this.tail = 0
  }
}

function readMuted(): boolean {
  try {
    return localStorage.getItem(MUTE_KEY) === '1'
  } catch {
    return false
  }
}

// ── One client per page ─────────────────────────────────────────────────────

let active: JarvisClient | null = null

/** Start Jarvis for this tablet; returns the stop function. */
export function startJarvis(client: string | null): () => void {
  if (!client) {
    jarvisView.set({ ...OFF, reason: 'no_client' })
    return () => jarvisView.set(OFF)
  }
  const instance = new JarvisClient(client)
  active = instance
  instance.start()
  return () => {
    instance.stop()
    if (active === instance) active = null
  }
}

export const setJarvisMuted = (muted: boolean) => active?.setMuted(muted)
export const reconnectJarvis = () => active?.reconnect()
export const useJarvis = (): JarvisView => React.useSyncExternalStore(jarvisView.subscribe, jarvisView.get)
