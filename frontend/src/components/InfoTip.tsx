"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Info } from "lucide-react";

let fallbackWired = false;

function ensurePopoverHintFallback() {
  if (fallbackWired || typeof document === "undefined") return;
  fallbackWired = true;
  const probe = document.createElement("div");
  probe.setAttribute("popover", "hint");
  if ((probe as HTMLElement & { popover?: string }).popover !== "hint") {
    document.addEventListener(
      "beforetoggle",
      (event: Event) => {
        const target = event.target as (HTMLElement & { popover?: string }) | null;
        const toggleEvent = event as Event & { newState?: string };
        if (!target || !target.id) return;
        const isToggletip =
          target.getAttribute("popover") === "hint" &&
          document.querySelector(`[popovertarget="${CSS.escape(target.id)}"]`);
        if (toggleEvent.newState === "open" && isToggletip) {
          target.popover = "auto";
        }
      },
      true,
    );
  }
}

export function InfoTip({
  label,
  text,
  className = "",
}: {
  label: string;
  text: string;
  className?: string;
}) {
  const id = useId();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    ensurePopoverHintFallback();
    const pop = popoverRef.current;
    if (!pop) return;
    const onToggle = (event: Event) => {
      const next = (event as Event & { newState?: string }).newState;
      if (next === "open" || next === "closed") {
        setExpanded(next === "open");
      } else {
        setExpanded(pop.matches(":popover-open"));
      }
    };
    pop.addEventListener("toggle", onToggle);
    return () => pop.removeEventListener("toggle", onToggle);
  }, []);

  const triggerProps = {
    interestfor: id,
    popovertarget: id,
    popovertargetaction: "show",
  } as Record<string, string>;

  return (
    <span className={`zeia-tip-wrap ${className}`}>
      <button
        ref={triggerRef}
        type="button"
        className="zeia-tip-btn"
        aria-label={label}
        aria-expanded={expanded}
        {...triggerProps}
      >
        <Info size={14} aria-hidden="true" />
      </button>
      <div ref={popoverRef} id={id} popover="hint" role="tooltip" className="zeia-tip-popover">
        {text}
      </div>
    </span>
  );
}
