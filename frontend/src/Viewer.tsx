import { OrbitControls } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";
import { useMemo } from "react";
import * as THREE from "three";
import type { PreviewMesh } from "./api";

function stressColor(value: number, low: number, high: number): [number, number, number] {
  const span = high - low;
  const t = span === 0 ? 0.5 : Math.min(1, Math.max(0, (value - low) / span));
  const stops: [number, number, number][] = [
    [0.11, 0.31, 0.54],
    [0.95, 0.89, 0.48],
    [0.7, 0.23, 0.23],
  ];
  const scaled = t * (stops.length - 1);
  const index = Math.min(stops.length - 2, Math.floor(scaled));
  const mix = scaled - index;
  const start = stops[index];
  const end = stops[index + 1];
  return [
    start[0] + (end[0] - start[0]) * mix,
    start[1] + (end[1] - start[1]) * mix,
    start[2] + (end[2] - start[2]) * mix,
  ];
}

function Solid({ preview }: { preview: PreviewMesh }) {
  const geometry = useMemo(() => {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute(
      "position",
      new THREE.BufferAttribute(new Float32Array(preview.positions_mm.flat()), 3),
    );
    geo.setIndex(preview.triangles);
    const colors = new Float32Array(preview.nodal_von_mises_mpa.length * 3);
    preview.nodal_von_mises_mpa.forEach((value, index) => {
      const [red, green, blue] = stressColor(value, preview.surface_min_mpa, preview.surface_max_mpa);
      colors[index * 3] = red;
      colors[index * 3 + 1] = green;
      colors[index * 3 + 2] = blue;
    });
    geo.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    geo.computeVertexNormals();
    return geo;
  }, [preview]);

  const center = useMemo(() => {
    const box = new THREE.Box3().setFromBufferAttribute(
      geometry.getAttribute("position") as THREE.BufferAttribute,
    );
    const middle = new THREE.Vector3();
    const size = new THREE.Vector3();
    box.getCenter(middle);
    box.getSize(size);
    return { middle, distance: Math.max(size.x, size.y, size.z) * 1.8 };
  }, [geometry]);

  return (
    <Canvas
      camera={{
        position: [
          center.middle.x + center.distance,
          center.middle.y + center.distance * 0.6,
          center.middle.z + center.distance,
        ],
        fov: 40,
      }}
    >
      <color attach="background" args={["#f6f3ec"]} />
      <ambientLight intensity={0.7} />
      <directionalLight position={[center.distance, center.distance, center.distance]} />
      <mesh geometry={geometry}>
        <meshStandardMaterial vertexColors side={THREE.DoubleSide} roughness={0.65} />
      </mesh>
      <OrbitControls target={center.middle} />
    </Canvas>
  );
}

export function Viewer({ preview }: { preview: PreviewMesh }) {
  return (
    <div className="flex h-full min-h-80 flex-col" data-testid="viewer">
      <div className="h-96">
        <Solid preview={preview} />
      </div>
      <div className="px-4 pb-4" data-testid="color-scale">
        <div className="h-3 rounded-sm bg-gradient-to-r from-[#1c4f8a] via-[#f2e37a] to-[#b33a3a]" />
        <div className="mt-1 flex justify-between text-sm">
          <span>
            {preview.surface_min_mpa} {preview.scalar_unit}
          </span>
          <span>nodal von Mises, {preview.scalar_unit}</span>
          <span>
            {preview.surface_max_mpa} {preview.scalar_unit}
          </span>
        </div>
      </div>
    </div>
  );
}
