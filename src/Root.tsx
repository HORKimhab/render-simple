import { Composition } from "remotion";
import { Edit, EditProps } from "./Edit";

const defaultProps: EditProps = {
  source: "source.mp4",
  zoomSource: null,
  audio: null,
  startFrame: 0,
  frames: 60,
  fps: 60,
  width: 1920,
  height: 1080,
  outputWidth: 1920,
  outputHeight: 1080,
  boxColor: "#2b3040",
  cam: [[1, 0, 0]],
  boxes: [],
};

export const Root: React.FC = () => (
  <Composition
    id="Edit"
    component={Edit}
    defaultProps={defaultProps}
    durationInFrames={60}
    fps={60}
    width={1920}
    height={1080}
    calculateMetadata={({ props }) => ({
      durationInFrames: props.frames,
      fps: props.fps,
      width: props.outputWidth,
      height: props.outputHeight,
    })}
  />
);
