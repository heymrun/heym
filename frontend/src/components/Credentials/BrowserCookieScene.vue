<script setup lang="ts">
/** The picture of one step of the cookie guide. Its text says the same, so it is hidden from screen readers. */
defineProps<{ step: 1 | 2 | 3 | 4 }>();
</script>

<template>
  <svg
    viewBox="0 0 220 124"
    class="block w-full"
    aria-hidden="true"
    font-family="inherit"
    font-weight="600"
  >
    <!-- The window every step happens in. -->
    <rect
      x="10"
      y="8"
      width="200"
      height="108"
      rx="8"
      class="fill-background stroke-border"
    />
    <template v-if="step !== 4">
      <path
        d="M10 30V16a8 8 0 0 1 8-8h184a8 8 0 0 1 8 8v14z"
        class="fill-muted"
      />
      <circle
        v-for="x in [20, 28, 36]"
        :key="x"
        :cx="x"
        cy="19"
        r="2.5"
        class="fill-muted-foreground/40"
      />
      <rect
        x="46"
        y="13"
        width="124"
        height="12"
        rx="6"
        class="fill-background stroke-border"
      />
      <path
        d="M52.5 18.5v-1.3a2 2 0 0 1 4 0v1.3m-5 0h6v4h-6z"
        class="fill-none stroke-muted-foreground"
        stroke-width="1"
      />
      <rect
        x="62"
        y="17.5"
        width="52"
        height="3"
        rx="1.5"
        class="fill-muted-foreground/40"
      />
    </template>

    <template v-if="step === 1">
      <circle
        cx="110"
        cy="57"
        r="13"
        class="fill-primary/20"
      />
      <circle
        cx="110"
        cy="53.5"
        r="4.5"
        class="fill-primary"
      />
      <path
        d="M101.5 65.5a8.5 8.5 0 0 1 17 0a13 13 0 0 1-17 0z"
        class="fill-primary"
      />
      <g class="fill-emerald-600">
        <circle
          cx="121"
          cy="66"
          r="6"
        />
        <rect
          x="77"
          y="82"
          width="66"
          height="18"
          rx="9"
        />
      </g>
      <path
        d="M118.2 66.2l2 2l3.6-4"
        class="fill-none stroke-white"
        stroke-width="1.6"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
      <text
        x="110"
        y="94.5"
        text-anchor="middle"
        font-size="10"
        class="fill-white"
      >Signed in</text>
    </template>

    <template v-else-if="step === 2">
      <rect
        x="28"
        y="46"
        width="164"
        height="50"
        rx="8"
        class="fill-card stroke-border"
      />
      <g transform="translate(50 71)">
        <circle
          r="13"
          class="fill-amber-400"
        />
        <g class="fill-amber-800">
          <circle
            cx="-5"
            cy="-4"
            r="2"
          />
          <circle
            cx="4"
            cy="-6"
            r="1.7"
          />
          <circle
            cx="5"
            cy="4"
            r="2.2"
          />
          <circle
            cx="-4"
            cy="6"
            r="1.8"
          />
        </g>
      </g>
      <text
        x="70"
        y="69"
        font-size="10"
        class="fill-foreground"
      >Cookie-Editor</text>
      <text
        x="70"
        y="81"
        font-size="8"
        font-weight="400"
        class="fill-muted-foreground"
      >Free extension</text>
      <rect
        x="149"
        y="62"
        width="34"
        height="18"
        rx="9"
        class="fill-primary"
      />
      <text
        x="166"
        y="74.5"
        text-anchor="middle"
        font-size="10"
        class="fill-primary-foreground"
      >Add</text>
    </template>

    <template v-else-if="step === 3">
      <g transform="translate(190 19)">
        <circle
          r="9"
          class="fill-primary/20 stroke-primary"
        />
        <circle
          r="5.5"
          class="fill-amber-400"
        />
        <circle
          cx="-2"
          cy="-1.5"
          r="1.1"
          class="fill-amber-800"
        />
        <circle
          cx="2"
          cy="1.8"
          r="1.1"
          class="fill-amber-800"
        />
      </g>
      <rect
        x="80"
        y="34"
        width="122"
        height="76"
        rx="6"
        class="fill-card stroke-border"
      />
      <rect
        v-for="(width, row) in [66, 48]"
        :key="row"
        x="90"
        :y="43 + row * 10"
        :width="width"
        height="4"
        rx="2"
        class="fill-muted-foreground/30"
      />
      <rect
        x="90"
        y="64"
        width="102"
        height="16"
        rx="5"
        class="fill-primary"
      />
      <text
        x="141"
        y="75.5"
        text-anchor="middle"
        font-size="10"
        class="fill-primary-foreground"
      >1. Export</text>
      <rect
        x="90"
        y="86"
        width="102"
        height="16"
        rx="5"
        class="fill-primary/15 stroke-primary"
      />
      <text
        x="141"
        y="97.5"
        text-anchor="middle"
        font-size="10"
        class="fill-foreground"
      >2. JSON</text>
      <rect
        v-for="(width, row) in [46, 54, 38, 50]"
        :key="`page-${row}`"
        x="20"
        :y="42 + row * 12"
        :width="width"
        height="4"
        rx="2"
        class="fill-muted-foreground/20"
      />
    </template>

    <template v-else>
      <text
        x="22"
        y="25"
        font-size="9"
        class="fill-foreground"
      >Website address</text>
      <rect
        x="22"
        y="30"
        width="176"
        height="16"
        rx="4"
        class="fill-card stroke-border"
      />
      <text
        x="28"
        y="41.5"
        font-size="9"
        font-weight="400"
        class="fill-muted-foreground"
      >https://app.example.com</text>
      <text
        x="22"
        y="59"
        font-size="9"
        class="fill-foreground"
      >Session cookies</text>
      <rect
        x="22"
        y="64"
        width="176"
        height="22"
        rx="4"
        class="fill-primary/10 stroke-primary"
      />
      <circle
        v-for="dot in 10"
        :key="dot"
        :cx="24 + dot * 7"
        cy="75"
        r="2"
        class="fill-foreground"
      />
      <rect
        x="151"
        y="68"
        width="42"
        height="14"
        rx="4"
        class="fill-card stroke-border"
      />
      <text
        x="172"
        y="78.5"
        text-anchor="middle"
        font-size="9"
        class="fill-foreground"
      >Paste</text>
      <rect
        x="150"
        y="93"
        width="48"
        height="16"
        rx="5"
        class="fill-primary"
      />
      <text
        x="174"
        y="104.5"
        text-anchor="middle"
        font-size="10"
        class="fill-primary-foreground"
      >Create</text>
    </template>
  </svg>
</template>
