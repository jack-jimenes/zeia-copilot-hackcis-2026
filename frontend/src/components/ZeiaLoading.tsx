import Image from "next/image";

export function ZeiaAvatar({ className = "", decorative = false }: { className?: string; decorative?: boolean }) {
  return <Image
    src="/zeia-avatar.png"
    alt={decorative ? "" : "Avatar de Zeia"}
    width={320}
    height={320}
    loading="eager"
    unoptimized
    className={`zeia-avatar ${className}`}
  />;
}

export function ZeiaLoading({ title, detail, layout = "panel", progress }: {
  title: string;
  detail?: string;
  layout?: "screen" | "panel" | "inline";
  progress?: number;
}) {
  return <div className="zeia-loading" data-layout={layout}>
    <div className="zeia-loading-copy">
      <div role="status">
        <p className="zeia-loading-title">{title}</p>
        {detail && <p className="zeia-loading-detail">{detail}</p>}
      </div>
      {progress === undefined
        ? <span className="zeia-loading-track" aria-hidden="true"/>
        : <progress className="zeia-loading-progress" aria-label={title} value={progress} max={100}/>}
    </div>
    <span className="zeia-loading-portrait"><ZeiaAvatar decorative/></span>
  </div>;
}
