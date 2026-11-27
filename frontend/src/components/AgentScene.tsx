import {
  Canvas,
  useFrame,
} from "@react-three/fiber";

import {
  Float,
  Html,
  Line,
  OrbitControls,
  Sparkles,
} from "@react-three/drei";

import {
  useMemo,
  useRef,
} from "react";

import * as THREE from "three";


interface AgentSceneProps {
  activeStage: string;
  completed: boolean;
  failed: boolean;
}


interface NodeDefinition {
  name: string;
  shortName: string;
  color: string;
  position: [
    number,
    number,
    number,
  ];
  stages: string[];
}


interface AgentNodeProps {
  definition: NodeDefinition;
  index: number;
  state:
    | "idle"
    | "active"
    | "complete"
    | "failed";
}


const NODES: NodeDefinition[] = [
  {
    name: "Requirement Agent",
    shortName: "ANALYZE",
    color: "#35d5ff",
    position: [-3.25, 0.7, 0],
    stages: [
      "requirement_analysis",
    ],
  },
  {
    name: "Model Router",
    shortName: "ROUTE",
    color: "#8c7cff",
    position: [-1.65, 1.85, 0.35],
    stages: [
      "model_routing",
      "model_validation",
      "model_validation_passed",
      "execution_mode_selected",
      "model_roster",
      "lead_model_selected",
    ],
  },
  {
    name: "Coding Ensemble",
    shortName: "BUILD",
    color: "#c26dff",
    position: [0, 0.15, 1],
    stages: [
      "planning",
      "parallel_generation",
      "candidate_completed",
      "candidate_failed",
      "candidate_recovered",
      "candidate_selected",
      "code_saved",
      "code_preview_ready",
    ],
  },
  {
    name: "Testing Agent",
    shortName: "TEST",
    color: "#ff75bd",
    position: [1.65, 1.85, 0.35],
    stages: [
      "test_generation",
      "tests_saved",
      "test_failure_classified",
      "test_repairing",
      "tests_repaired",
      "debugger_noop",
    ],
  },
  {
    name: "Secure Verifier",
    shortName: "VERIFY",
    color: "#45e6a1",
    position: [3.25, 0.7, 0],
    stages: [
      "static_validation",
      "static_validation_passed",
      "docker_execution",
      "source_failure_classified",
      "debugging",
      "correction_applied",
      "completed",
      "pipeline_error",
      "backend_error",
      "tests_failed",
    ],
  },
];


function nodeColor(
  definition: NodeDefinition,
  state:
    | "idle"
    | "active"
    | "complete"
    | "failed",
): string {
  if (state === "failed") {
    return "#ff5678";
  }

  if (state === "complete") {
    return "#45e6a1";
  }

  if (state === "active") {
    return definition.color;
  }

  return "#3b4764";
}


function AgentNode({
  definition,
  index,
  state,
}: AgentNodeProps) {
  const group =
    useRef<THREE.Group>(null);

  const core =
    useRef<THREE.Mesh>(null);

  const ring =
    useRef<THREE.Mesh>(null);

  const isActive =
    state === "active" ||
    state === "failed";

  const color = nodeColor(
    definition,
    state,
  );

  useFrame(
    (
      frameState,
      delta,
    ) => {
      const elapsed =
        frameState.clock
          .elapsedTime;

      if (group.current) {
        group.current.position.y =
          definition.position[1] +
          Math.sin(
            elapsed * 1.25 +
              index,
          ) *
            0.08;
      }

      if (core.current) {
        core.current.rotation.x +=
          delta *
          (isActive ? 0.8 : 0.3);

        core.current.rotation.y +=
          delta *
          (isActive ? 1 : 0.4);

        const scale =
          1 +
          Math.sin(
            elapsed *
              (isActive ? 4 : 2) +
              index,
          ) *
            (isActive
              ? 0.11
              : 0.035);

        core.current.scale.setScalar(
          scale,
        );
      }

      if (ring.current) {
        ring.current.rotation.z +=
          delta *
          (isActive ? 1.4 : 0.35);
      }
    },
  );

  return (
    <Float
      speed={isActive ? 2.4 : 1}
      floatIntensity={
        isActive ? 0.32 : 0.12
      }
      rotationIntensity={0.08}
    >
      <group
        ref={group}
        position={
          definition.position
        }
      >
        <mesh ref={core}>
          <icosahedronGeometry
            args={[0.42, 2]}
          />

          <meshStandardMaterial
            color={color}
            emissive={color}
            emissiveIntensity={
              isActive ? 2.4 : 0.75
            }
            metalness={0.82}
            roughness={0.16}
          />
        </mesh>

        <mesh
          ref={ring}
          rotation={[
            Math.PI / 2,
            0,
            index * 0.32,
          ]}
        >
          <torusGeometry
            args={[
              0.67,
              0.018,
              10,
              72,
            ]}
          />

          <meshBasicMaterial
            color={color}
            transparent
            opacity={
              isActive ? 0.9 : 0.28
            }
          />
        </mesh>

        <mesh>
          <sphereGeometry
            args={[0.58, 20, 20]}
          />

          <meshBasicMaterial
            color={color}
            transparent
            opacity={
              isActive ? 0.1 : 0.025
            }
          />
        </mesh>

        {isActive && (
          <pointLight
            color={color}
            intensity={18}
            distance={4}
            decay={2}
          />
        )}

        <Html
          center
          position={[0, -0.82, 0]}
          distanceFactor={7.5}
          style={{
            pointerEvents: "none",
          }}
        >
          <div
            className={
              "agent-scene-label " +
              `is-${state}`
            }
          >
            <span>
              {definition.shortName}
            </span>

            <strong>
              {definition.name}
            </strong>
          </div>
        </Html>
      </group>
    </Float>
  );
}


function ForgeCore({
  completed,
  failed,
  active,
}: {
  completed: boolean;
  failed: boolean;
  active: boolean;
}) {
  const group =
    useRef<THREE.Group>(null);

  const core =
    useRef<THREE.Mesh>(null);

  const shell =
    useRef<THREE.Mesh>(null);

  const ringOne =
    useRef<THREE.Mesh>(null);

  const ringTwo =
    useRef<THREE.Mesh>(null);

  useFrame(
    (
      state,
      delta,
    ) => {
      const elapsed =
        state.clock.elapsedTime;

      if (group.current) {
        group.current.position.y =
          -0.95 +
          Math.sin(
            elapsed * 0.75,
          ) *
            0.08;
      }

      if (core.current) {
        core.current.rotation.x +=
          delta * 0.25;

        core.current.rotation.y +=
          delta * 0.42;

        core.current.scale.setScalar(
          1 +
            Math.sin(
              elapsed * 2.7,
            ) *
              (active
                ? 0.08
                : 0.035),
        );
      }

      if (shell.current) {
        shell.current.rotation.x -=
          delta * 0.13;

        shell.current.rotation.z +=
          delta * 0.18;
      }

      if (ringOne.current) {
        ringOne.current.rotation.z +=
          delta * 0.65;
      }

      if (ringTwo.current) {
        ringTwo.current.rotation.z -=
          delta * 0.42;
      }
    },
  );

  const color = failed
    ? "#ff5678"
    : completed
      ? "#45e6a1"
      : "#8f72ff";

  const status = failed
    ? "RECOVERY"
    : completed
      ? "VERIFIED"
      : active
        ? "PROCESSING"
        : "STANDBY";

  return (
    <group
      ref={group}
      position={[0, -0.95, 0.65]}
    >
      <mesh ref={core}>
        <icosahedronGeometry
          args={[0.68, 3]}
        />

        <meshStandardMaterial
          color={color}
          emissive={color}
          emissiveIntensity={
            active ? 2.2 : 1.1
          }
          metalness={0.86}
          roughness={0.12}
        />
      </mesh>

      <mesh ref={shell}>
        <icosahedronGeometry
          args={[0.92, 2]}
        />

        <meshBasicMaterial
          color="#b69aff"
          wireframe
          transparent
          opacity={0.22}
        />
      </mesh>

      <mesh
        ref={ringOne}
        rotation={[
          Math.PI / 2,
          0,
          0,
        ]}
      >
        <torusGeometry
          args={[
            1.18,
            0.018,
            10,
            100,
          ]}
        />

        <meshBasicMaterial
          color="#46dcff"
          transparent
          opacity={0.62}
        />
      </mesh>

      <mesh
        ref={ringTwo}
        rotation={[
          Math.PI / 2.7,
          Math.PI / 4,
          0,
        ]}
      >
        <torusGeometry
          args={[
            1.48,
            0.012,
            8,
            100,
          ]}
        />

        <meshBasicMaterial
          color="#ff73c2"
          transparent
          opacity={0.36}
        />
      </mesh>

      <pointLight
        color={color}
        intensity={28}
        distance={7}
        decay={2}
      />

      <Html
        center
        position={[0, -1.3, 0]}
        distanceFactor={7.5}
        style={{
          pointerEvents: "none",
        }}
      >
        <div className="forge-core-label">
          <span>FORGE CORE</span>
          <strong>{status}</strong>
        </div>
      </Html>
    </group>
  );
}


function DataOrb({
  index,
  active,
}: {
  index: number;
  active: boolean;
}) {
  const mesh =
    useRef<THREE.Mesh>(null);

  useFrame((state) => {
    if (!mesh.current) {
      return;
    }

    const elapsed =
      state.clock.elapsedTime;

    const radius =
      2.05 + index * 0.13;

    const speed =
      0.32 + index * 0.035;

    const angle =
      elapsed * speed +
      index * 1.4;

    mesh.current.position.set(
      Math.cos(angle) * radius,
      -0.9 +
        Math.sin(
          angle * 1.7,
        ) *
          0.38,
      0.7 +
        Math.sin(angle) *
          0.7,
    );
  });

  return (
    <mesh ref={mesh}>
      <sphereGeometry
        args={[
          active ? 0.055 : 0.035,
          10,
          10,
        ]}
      />

      <meshBasicMaterial
        color={
          index % 2 === 0
            ? "#52e0ff"
            : "#c583ff"
        }
        transparent
        opacity={
          active ? 0.9 : 0.4
        }
      />
    </mesh>
  );
}


function SceneContent({
  activeStage,
  completed,
  failed,
}: AgentSceneProps) {
  const activeIndex =
    useMemo(
      () =>
        NODES.findIndex(
          (node) =>
            node.stages.includes(
              activeStage,
            ),
        ),
      [activeStage],
    );

  const nodeStates =
    useMemo(
      () =>
        NODES.map(
          (
            _node,
            index,
          ):
            | "idle"
            | "active"
            | "complete"
            | "failed" => {
            if (completed) {
              return "complete";
            }

            if (
              failed &&
              (
                index === activeIndex ||
                activeIndex < 0
              )
            ) {
              return "failed";
            }

            if (index === activeIndex) {
              return "active";
            }

            if (
              activeIndex >= 0 &&
              index < activeIndex
            ) {
              return "complete";
            }

            return "idle";
          },
        ),
      [
        activeIndex,
        completed,
        failed,
      ],
    );

  const active =
    activeIndex >= 0 &&
    !completed &&
    !failed;

  return (
    <>
      <ambientLight
        intensity={0.35}
      />

      <directionalLight
        position={[2, 5, 5]}
        intensity={1.7}
        color="#cad5ff"
      />

      <Sparkles
        count={90}
        scale={[9, 5, 4]}
        size={1.25}
        speed={0.28}
        color="#9d8cff"
        opacity={0.45}
      />

      {NODES.slice(
        0,
        -1,
      ).map(
        (
          definition,
          index,
        ) => {
          const next =
            NODES[index + 1];

          const lineActive =
            completed ||
            (
              activeIndex > index
            );

          return (
            <Line
              key={
                definition.shortName
              }
              points={[
                definition.position,
                next.position,
              ]}
              color={
                lineActive
                  ? "#56dfff"
                  : "#38435e"
              }
              lineWidth={
                lineActive ? 1.4 : 0.7
              }
              transparent
              opacity={
                lineActive ? 0.8 : 0.25
              }
            />
          );
        },
      )}

      {NODES.map(
        (
          definition,
          index,
        ) => (
          <AgentNode
            key={
              definition.shortName
            }
            definition={
              definition
            }
            index={index}
            state={
              nodeStates[index]
            }
          />
        ),
      )}

      <ForgeCore
        completed={completed}
        failed={failed}
        active={active}
      />

      {Array.from(
        {
          length: 7,
        },
        (
          _value,
          index,
        ) => (
          <DataOrb
            key={index}
            index={index}
            active={active}
          />
        ),
      )}

      <OrbitControls
        enablePan={false}
        enableZoom={false}
        minPolarAngle={
          Math.PI / 2.7
        }
        maxPolarAngle={
          Math.PI / 1.85
        }
        autoRotate={!active}
        autoRotateSpeed={0.22}
      />
    </>
  );
}


export default function AgentScene(
  props: AgentSceneProps,
) {
  return (
    <div
      className="agent-scene"
      aria-hidden="true"
    >
      <Canvas
        dpr={[1, 1.5]}
        camera={{
          position: [
            0,
            1.15,
            8.1,
          ],
          fov: 43,
        }}
        gl={{
          antialias: true,
          alpha: true,
          powerPreference:
            "high-performance",
        }}
      >
        <SceneContent
          {...props}
        />
      </Canvas>
    </div>
  );
}
