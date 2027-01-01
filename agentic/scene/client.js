// Built from frontend/src/scene/client.ts (npm run build:scene). Do not edit.
// src/scene/client.ts
/** At most one call a frame, with the latest arguments. */
function perFrame(run) {
	let args = null;
	return (...next) => {
		if (!args) requestAnimationFrame(() => {
			const now = args;
			args = null;
			run(...now);
		});
		args = next;
	};
}
async function openStadium(host, opening) {
	let canvas = document.createElement("canvas");
	host.prepend(canvas);
	let open = true;
	const size = () => [
		host.clientWidth || innerWidth,
		host.clientHeight || innerHeight,
		devicePixelRatio || 1
	];
	const [width, height, dpr] = size();
	const options = {
		motion: opening.motion,
		view: opening.view,
		width,
		height,
		dpr,
		cores: navigator.hardwareConcurrency
	};
	const failed = () => {
		if (!open) return;
		open = false;
		opening.onFail?.();
	};
	let stadium;
	let end = () => stadium.dispose();
	try {
		if (!("transferControlToOffscreen" in canvas) || typeof Worker !== "function") throw new Error("no worker drawing");
		const remote = await viaWorker(canvas, opening.worker(), options, opening.onStep, failed);
		stadium = remote.stadium;
		end = remote.end;
	} catch {
		canvas.remove();
		canvas = document.createElement("canvas");
		host.prepend(canvas);
		try {
			const { createStadium } = await opening.scene();
			stadium = await createStadium(canvas, {
				...options,
				onStep: opening.onStep,
				onFail: failed
			});
		} catch (error) {
			canvas.remove();
			throw error;
		}
	}
	const shown = () => stadium.show(!document.hidden);
	document.addEventListener("visibilitychange", shown);
	shown();
	return {
		...stadium,
		resize: () => stadium.resize(...size()),
		dispose() {
			open = false;
			document.removeEventListener("visibilitychange", shown);
			end();
			canvas.remove();
		}
	};
}
function viaWorker(canvas, worker, options, onStep, onFail) {
	return new Promise((resolve, reject) => {
		let ready = false;
		let inPlay = false;
		let count = 0;
		const balls = /* @__PURE__ */ new Map();
		const end = () => {
			worker.terminate();
			balls.forEach((done) => done(null));
			balls.clear();
			inPlay = false;
		};
		const fail = (why) => {
			end();
			if (ready) onFail();
			else reject(new Error(why));
		};
		const send = (order, hand = []) => worker.postMessage(order, hand);
		const call = (name) => (...args) => send({
			call: name,
			args
		});
		const stadium = {
			start: call("start"),
			show: call("show"),
			veil: call("veil"),
			setView: call("setView"),
			blend: call("blend"),
			pointer: call("pointer"),
			busy: call("busy"),
			speaker: call("speaker"),
			cheer: call("cheer"),
			resize: call("resize"),
			dispose: end,
			playing: () => inPlay,
			bowl(outcome) {
				if (inPlay) return Promise.resolve(null);
				inPlay = true;
				count += 1;
				const id = count;
				return new Promise((done) => {
					balls.set(id, done);
					send({
						bowl: id,
						outcome
					});
				});
			}
		};
		worker.onerror = (e) => fail(e.message || "the worker did not start");
		worker.onmessage = ({ data }) => {
			if ("step" in data) onStep?.(data.step);
			else if ("idle" in data) inPlay = false;
			else if ("bowl" in data) {
				balls.get(data.bowl)?.(data.outcome);
				balls.delete(data.bowl);
			} else if ("fail" in data) fail(data.fail);
			else {
				ready = true;
				resolve({
					stadium,
					end
				});
			}
		};
		const off = canvas.transferControlToOffscreen();
		send({
			open: off,
			options
		}, [off]);
	});
}
export { openStadium, perFrame };
