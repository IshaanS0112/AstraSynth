import React, { useEffect, useRef, useState } from 'react';

interface MissionControl3DProps {
  terrainData: any;
  rovers: any[];
  plannedPaths: any[];
  activeLayer: string;
}

export const MissionControl3D: React.FC<MissionControl3DProps> = ({
  terrainData,
  rovers,
  plannedPaths,
  activeLayer,
}) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [rotation, setRotation] = useState({ x: 0.5, z: 0.5 });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const render = () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.save();
      ctx.translate(canvas.width / 2, canvas.height / 2);
      ctx.rotate(rotation.z);

      // Simple isometric projection of terrain
      const size = 200;
      ctx.strokeStyle = '#444';
      ctx.lineWidth = 1;

      // Draw Grid
      for (let i = -size; i <= size; i += 20) {
        ctx.beginPath();
        ctx.moveTo(i, -size);
        ctx.lineTo(i, size);
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(-size, i);
        ctx.lineTo(size, i);
        ctx.stroke();
      }

      // Draw Rovers
      rovers.forEach((rover, idx) => {
        ctx.fillStyle = idx === 0 ? '#00ffcc' : '#ffcc00';
        ctx.beginPath();
        ctx.arc(rover.position.x % size, rover.position.y % size, 5, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = 'white';
        ctx.fillText(rover.id, rover.position.x % size + 6, rover.position.y % size - 6);
      });

      ctx.restore();
    };

    render();
  }, [rotation, rovers, plannedPaths, activeLayer]);

  return (
    <div className="relative w-full h-full bg-zinc-950 border border-zinc-800 rounded-lg overflow-hidden">
      <canvas
        ref={canvasRef}
        width={800}
        height={600}
        className="w-full h-full cursor-move"
        onMouseMove={(e) => {
          if (e.buttons === 1) {
            setRotation(prev => ({
              x: prev.x + e.movementX * 0.01,
              z: prev.z + e.movementY * 0.01
            }));
          }
        }}
      />
      <div className="absolute top-4 left-4 bg-zinc-900/80 p-2 text-xs text-zinc-400 border border-zinc-700 rounded">
        View: {activeLayer} | Drag to Rotate
      </div>
    </div>
  );
};
