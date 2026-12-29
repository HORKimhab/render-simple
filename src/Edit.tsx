import { Audio, Video } from "@remotion/media";
import {
  AbsoluteFill,
  interpolate,
  staticFile,
  useCurrentFrame,
} from "remotion";

type BoxKey = { f: number; x: number; y: number; w: number; h: number };

export type Box = { id: string; from: number; to: number; keys: BoxKey[] };

export type EditProps = {
  source: string;
  zoomSource: string | null;
  audio: string | null;
  startFrame: number;
  frames: number;
  fps: number;
  width: number;
  height: number;
  outputWidth: number;
  outputHeight: number;
  boxColor: string;
  cam: number[][];
  boxes: Box[];
};

const valueAt = (
  keys: BoxKey[],
  frame: number,
  prop: "x" | "y" | "w" | "h",
) =>
  keys.length === 1
    ? keys[0][prop]
    : interpolate(
        frame,
        keys.map((k) => k.f),
        keys.map((k) => k[prop]),
        { extrapolateLeft: "clamp", extrapolateRight: "clamp" },
      );

const cameraAt = (cam: number[][], frame: number) =>
  cam[Math.min(frame, cam.length - 1)];

const Boxes: React.FC<{
  boxes: Box[];
  startFrame: number;
  color: string;
}> = ({ boxes, startFrame, color }) => {
  const frame = useCurrentFrame() + startFrame;
  return boxes
    .filter((b) => frame >= b.from && frame < b.to)
    .map((b, i) => (
      <div
        key={`${b.id}-${i}`}
        style={{
          position: "absolute",
          left: valueAt(b.keys, frame, "x"),
          top: valueAt(b.keys, frame, "y"),
          width: valueAt(b.keys, frame, "w"),
          height: valueAt(b.keys, frame, "h"),
          backgroundColor: color,
        }}
      />
    ));
};

const Camera: React.FC<{
  cam: number[][];
  startFrame: number;
  children: React.ReactNode;
}> = ({ cam, startFrame, children }) => {
  const frame = useCurrentFrame() + startFrame;
  const [zoom, x, y] = cameraAt(cam, frame);
  return (
    <AbsoluteFill
      style={{
        transformOrigin: "0 0",
        transform: `scale(${zoom}) translate(${-x}px, ${-y}px)`,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};

const Recording: React.FC<EditProps> = (p) => {
  const frame = useCurrentFrame() + p.startFrame;
  const [zoom] = cameraAt(p.cam, frame);
  const source = p.zoomSource && zoom > 1 ? p.zoomSource : p.source;
  return (
    <Video
      key={source}
      src={staticFile(source)}
      trimBefore={p.startFrame}
      muted
      style={{ width: p.width, height: p.height }}
    />
  );
};

export const Edit: React.FC<EditProps> = (p) => (
  <AbsoluteFill style={{ backgroundColor: "black", overflow: "hidden" }}>
    <div
      style={{
        position: "absolute",
        width: p.width,
        height: p.height,
        transformOrigin: "0 0",
        transform: `scale(${p.outputWidth / p.width}, ${p.outputHeight / p.height})`,
      }}
    >
      <Camera cam={p.cam} startFrame={p.startFrame}>
        <Recording {...p} />
        <Boxes boxes={p.boxes} startFrame={p.startFrame} color={p.boxColor} />
      </Camera>
    </div>
    {p.audio ? (
      <Audio src={staticFile(p.audio)} trimBefore={p.startFrame} />
    ) : null}
  </AbsoluteFill>
);
