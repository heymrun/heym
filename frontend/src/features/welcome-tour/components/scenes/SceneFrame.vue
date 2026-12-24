<template>
  <svg
    class="scene"
    viewBox="0 0 600 300"
    aria-hidden="true"
    focusable="false"
  >
    <slot />
  </svg>
</template>

<style>
/* Shared by all scenes. `is-on` marks everything that has had its step, `--delay` staggers it. */
.scene {
  display: block;
  width: 100%;
  height: 100%;
}

.scene text {
  fill: hsl(var(--foreground));
  font-size: 13px;
  font-weight: 600;
}

.scene text.scene-muted {
  fill: hsl(var(--muted-foreground));
  font-size: 12px;
  font-weight: 500;
}

.scene text.scene-small {
  font-size: 12px;
}

.scene-surface {
  fill: hsl(var(--card));
  stroke: hsl(var(--border));
}

.scene-divider {
  stroke: hsl(var(--border));
}

.scene-pop,
.scene-fade {
  opacity: 0;
  transition: opacity 0.2s ease, transform 0.2s ease;
}

.scene-pop {
  transform: translateY(6px) scale(0.86);
  transform-box: fill-box;
  transform-origin: center;
}

.scene-pop.is-on,
.scene-fade.is-on {
  opacity: 1;
  transform: none;
  transition:
    opacity 0.3s ease var(--delay, 0s),
    transform 0.5s cubic-bezier(0.34, 1.4, 0.64, 1) var(--delay, 0s);
}

@media (prefers-reduced-motion: reduce) {
  .scene * {
    animation: none !important;
    transition: none !important;
  }
}
</style>
