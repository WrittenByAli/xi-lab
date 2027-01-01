/*
 * The page's side of the 3D stadium. It puts a canvas in `host` and runs the scene
 * (stadium.ts) in a worker, so drawing never holds up scrolling or typing. A browser that
 * cannot draw from a worker runs the same scene on the page instead.
 *
 * The Selection Room uses this as a built file, agentic/scene/client.js.
 */
import type { News, Order, Outcome, Stadium, StadiumOptions, Step } from './stadium'

export interface Opening extends Pick<StadiumOptions, 'motion' | 'view' | 'onFail' | 'onStep'> {
  /** Start the worker, and load the scene's own code: each site keeps them elsewhere. */
  worker: () => Worker
  scene: () => Promise<{ createStadium: (canvas: HTMLCanvasElement, options: StadiumOptions) => Promise<Stadium> }>
}

export interface Backdrop extends Omit<Stadium, 'resize' | 'show'> {
  resize: () => void
}

/** At most one call a frame, with the latest arguments. */
export function perFrame<A extends unknown[]>(run: (...args: A) => void): (...args: A) => void {
  let args: A | null = null
  return (...next) => {
    if (!args) {
      requestAnimationFrame(() => {
        const now = args as A
        args = null
        run(...now)
      })
    }
    args = next
  }
}

export async function openStadium(host: HTMLElement, opening: Opening): Promise<Backdrop> {
  let canvas = document.createElement('canvas')
  host.prepend(canvas)
  let open = true // until dispose, or a failure
  const size = (): [number, number, number] => [host.clientWidth || innerWidth, host.clientHeight || innerHeight, devicePixelRatio || 1]
  const [width, height, dpr] = size()
  const options = { motion: opening.motion, view: opening.view, width, height, dpr, cores: navigator.hardwareConcurrency }
  const failed = () => {
    if (!open) return
    open = false
    opening.onFail?.()
  }

  let stadium: Stadium
  let end = () => stadium.dispose()
  try {
    if (!('transferControlToOffscreen' in canvas) || typeof Worker !== 'function') throw new Error('no worker drawing')
    const remote = await viaWorker(canvas, opening.worker(), options, opening.onStep, failed)
    stadium = remote.stadium
    end = remote.end
  } catch {
    // A canvas handed to a worker cannot be taken back.
    canvas.remove()
    canvas = document.createElement('canvas')
    host.prepend(canvas)
    try {
      const { createStadium } = await opening.scene()
      stadium = await createStadium(canvas, { ...options, onStep: opening.onStep, onFail: failed })
    } catch (error) {
      canvas.remove()
      throw error
    }
  }

  const shown = () => stadium.show(!document.hidden)
  document.addEventListener('visibilitychange', shown)
  shown()
  return {
    ...stadium,
    resize: () => stadium.resize(...size()),
    dispose() {
      open = false
      document.removeEventListener('visibilitychange', shown)
      end()
      canvas.remove()
    },
  }
}

function viaWorker(
  canvas: HTMLCanvasElement,
  worker: Worker,
  options: StadiumOptions,
  onStep: ((step: Step) => void) | undefined,
  onFail: () => void,
): Promise<{ stadium: Stadium; end: () => void }> {
  return new Promise((resolve, reject) => {
    let ready = false
    let inPlay = false
    let count = 0
    const balls = new Map<number, (o: Outcome | null) => void>()
    const end = () => {
      worker.terminate()
      balls.forEach((done) => done(null))
      balls.clear()
      inPlay = false
    }
    const fail = (why: string) => {
      end()
      if (ready) onFail()
      else reject(new Error(why))
    }
    const send = (order: Order, hand: Transferable[] = []) => worker.postMessage(order, hand)
    const call =
      (name: Extract<Order, { call: unknown }>['call']) =>
      (...args: unknown[]) =>
        send({ call: name, args })
    const stadium: Stadium = {
      start: call('start'),
      show: call('show'),
      veil: call('veil'),
      setView: call('setView'),
      blend: call('blend'),
      pointer: call('pointer'),
      busy: call('busy'),
      speaker: call('speaker'),
      cheer: call('cheer'),
      resize: call('resize'),
      dispose: end,
      playing: () => inPlay,
      bowl(outcome) {
        if (inPlay) return Promise.resolve(null)
        inPlay = true
        count += 1
        const id = count
        return new Promise((done) => {
          balls.set(id, done)
          send({ bowl: id, outcome })
        })
      },
    }
    worker.onerror = (e) => fail(e.message || 'the worker did not start')
    worker.onmessage = ({ data }: MessageEvent<News>) => {
      if ('step' in data) onStep?.(data.step)
      else if ('idle' in data) inPlay = false
      else if ('bowl' in data) {
        balls.get(data.bowl)?.(data.outcome)
        balls.delete(data.bowl)
      } else if ('fail' in data) fail(data.fail)
      else {
        ready = true
        resolve({ stadium, end })
      }
    }
    const off = canvas.transferControlToOffscreen()
    send({ open: off, options }, [off])
  })
}
