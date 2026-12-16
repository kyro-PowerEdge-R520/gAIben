import { FC } from "react";
import { DownloadProgress } from "../api";

interface DownloadProgressBarProps {
  progress: DownloadProgress;
}

export const DownloadProgressBar: FC<DownloadProgressBarProps> = ({ progress }) => {
  const pct = Math.max(0, Math.min(100, progress.percent || 0));
  const mb = Math.round((progress.bytes_downloaded || 0) / (1024 * 1024));

  return (
    <div
      style={{
        width: "100%",
        textAlign: "left",
        padding: "var(--gaiben-space-sm) var(--gaiben-space-md)",
        borderRadius: "var(--gaiben-radius-md)",
        background: "var(--gaiben-bg-surface)",
        boxSizing: "border-box",
      }}
    >
      <div
        style={{
          fontSize: "11px",
          fontWeight: 600,
          marginBottom: "4px",
          wordBreak: "break-word",
          textAlign: "left",
        }}
      >
        {progress.current_item || "Working..."}
      </div>
      <div
        style={{
          width: "100%",
          height: "6px",
          borderRadius: "999px",
          background: "rgba(255, 255, 255, 0.14)",
          overflow: "hidden",
          marginBottom: "4px",
        }}
      >
        <div
          style={{
            width: `${pct}%`,
            height: "100%",
            background: "var(--gaiben-accent)",
            transition: "width 0.25s ease",
          }}
        />
      </div>
      <div style={{ fontSize: "10px", opacity: 0.8, textAlign: "left" }}>
        {pct.toFixed(0)}% • {mb} MB
      </div>
    </div>
  );
};
