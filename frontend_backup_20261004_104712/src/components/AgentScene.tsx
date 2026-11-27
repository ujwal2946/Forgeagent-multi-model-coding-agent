import { Float, Html, Line, Stars } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";


interface AgentSceneProps {
  activeStage: string;
  completed: boolean;
  failed: boolean;
}

interface AgentNodeProps {
  position: [number, number, number];
  label: string;
  color: string;
  active: boolean;
  completed: boolean;
}

const NODES = [
  {
    label: "Analyze",
    stages: ["requirement_analysis"],
    position: [-4.4, 0.3, 0] as [number, number, number],
  },
  {
    label: "Route",
    stages: ["model_routing", "model_selected"],
    position: [-2.2, 1.3, 0] as [number, number, number],
  },
  {
    label: "Build",
    stages: ["planning", "code_generation", "code_saved"],
    position: [0, 0.1, 0] as [number, number, number],
  },
  {
    label: "Test",
    stages: [
      "test_generation",
      "tests_saved",
      "static_validation",
      "static_validation_passed",
      "docker_execution",
    ],
    position: [2.2, 1.3, 0] as [number, number, number],
  },
  {
    label: "Verify",
    stages: [
      "debugging",
      "correction_applied",
      "completed",
      "tests_failed",
      "pipeline_error",
    ],
    position: [4.4, 0.3, 0] as [number, number, number],
  },
];

function AgentNode({
  position,
  label,
  color,
  active,
  completed,
}: AgentNodeProps) {
  const mesh = useRef<THREE.Mesh>(null);

  useFrame((state, delta) => {
    if (!mesh.current) {
      return;
    }

    mesh.current.rotation.x += delta * 0.18;
    mesh.current.rotation.y += delta * 0.3;

    const pulse = active
      ? 1 + Math.sin(state.clock.elapsedTime * 3) * 0.12
      : 1;

    mesh.current.scale.setScalar(pulse);
  });

  return (
    <Float
      speed={active ? 3 : 1.4}
      rotationIntensity={0.25}
      floatIntensity={active ? 0.6 : 0.25}
    >
      <group position={position}>
        <mesh ref={mesh}>
          <icosahedronGeometry args={[0.48, 1]} />
          <meshStandardMaterial
            color={color}
            emissive={color}
            emissiveIntensity={active ? 1.4 : completed ? 0.6 : 0.15}
            roughness={0.24}
            metalness={0.72}
            wireframe={!active && !completed}
          />
        </mesh>

        {active && (
          <mesh>
            <sphereGeometry args={[0.7, 24, 24]} />
            <meshBasicMaterial
              color={color}
              transparent
              opacity={0.09}
              side={THREE.BackSide}
            />
          </mesh>
        )}

        <Html
          center
          position={[0, -0.9, 0]}
          distanceFactor={9}
        >
          <div
            className={
              active
                ? "scene-label scene-label-active"
                : "scene-label"
            }
          >
            {label}
          </div>
        </Html>
      </group>
    </Float>
  );
}

function SceneContent({
  activeStage,
  completed,
  failed,
}: AgentSceneProps) {
  const activeIndex = useMemo(
    () =>
      NODES.findIndex((node) =>
        node.stages.includes(activeStage),
      ),
    [activeStage],
  );

  const linePoints = NODES.map(
    (node) => node.position,
  );

  return (
    <>
      <ambientLight intensity={0.45} />

      <pointLight
        position={[-5, 4, 5]}
        color="#7c5cff"
        intensity={35}
      />

      <pointLight
        position={[5, 2, 4]}
        color="#16d9e3"
        intensity={30}
      />

      <Stars
        radius={45}
        depth={22}
        count={650}
        factor={2}
        saturation={0}
        fade
        speed={0.25}
      />

      <Line
        points={linePoints}
        color={
          failed
            ? "#ff5470"
            : completed
              ? "#39e58c"
              : "#7259ff"
        }
        lineWidth={1.2}
        transparent
        opacity={0.42}
      />

      {NODES.map((node, index) => {
        const isActive = index === activeIndex;
        const isCompleted =
          completed ||
          (activeIndex >= 0 && index < activeIndex);

        let color = "#536078";

        if (isCompleted) {
          color = "#39e58c";
        }

        if (isActive) {
          color = "#8b6cff";
        }

        if (failed && isActive) {
          color = "#ff5470";
        }

        return (
          <AgentNode
            key={node.label}
            position={node.position}
            label={node.label}
            color={color}
            active={isActive}
            completed={isCompleted}
          />
        );
      })}
    </>
  );
}

export default function AgentScene(
  props: AgentSceneProps,
) {
  return (
    <div className="agent-scene">
      <Canvas
        camera={{
          position: [0, 0.6, 10],
          fov: 48,
        }}
        dpr={[1, 1.5]}
        gl={{
          antialias: true,
          alpha: true,
          powerPreference: "high-performance",
        }}
      >
        <SceneContent {...props} />
      </Canvas>
    </div>
  );
}