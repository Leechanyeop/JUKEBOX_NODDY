"use strict";

const noddyMotion = (() => {
  const joints = ["neckPitch", "neckRoll", "torsoPitch", "armLift", "elbowFlex"];

  function validate(clip) {
    if (clip?.version !== 1 || typeof clip.label !== "string" || !clip.label.trim()
        || !Array.isArray(clip.frames) || clip.frames.length < 2) {
      throw new Error("모션 JSON 형식을 확인하세요.");
    }
    let previousTime = -1;
    for (const frame of clip.frames) {
      if (!Number.isFinite(frame?.t) || frame.t <= previousTime
          || joints.some(joint => !Number.isFinite(frame[joint]) || Math.abs(frame[joint]) > 180)) {
        throw new Error("시간은 증가해야 하며 관절 각도는 -180°~180°여야 합니다.");
      }
      previousTime = frame.t;
    }
    if (clip.frames[0].t !== 0) throw new Error("첫 프레임의 t는 0이어야 합니다.");
    return clip;
  }

  function sample(clip, elapsed) {
    const frames = clip.frames;
    const duration = frames.at(-1).t;
    const t = Math.max(0, elapsed) % duration;
    const nextIndex = frames.findIndex(frame => frame.t > t);
    const from = frames[nextIndex - 1];
    const to = frames[nextIndex];
    const ratio = (t - from.t) / (to.t - from.t);
    const eased = ratio * ratio * (3 - 2 * ratio);
    const pose = { t };
    for (const joint of joints) pose[joint] = from[joint] + (to[joint] - from[joint]) * eased;
    return pose;
  }

  return { validate, sample };
})();
