// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
/** A synthetic trace passing through three layers of inspection. */
export function TraceGraphic() {
  return (
    <svg viewBox="0 0 440 260" aria-hidden className="h-full w-full text-primary">
      <defs>
        <pattern id="grid" width="16" height="16" patternUnits="userSpaceOnUse">
          <circle cx="2" cy="2" r="1" fill="currentColor" opacity=".25" />
        </pattern>
        <linearGradient id="glass" x2=".35" y2="1">
          <stop stopColor="#b2bdff" />
          <stop offset="1" stopColor="#6653ed" />
        </linearGradient>
        <path id="layer" d="M118 87 Q108 81 118 75 L209 25 Q220 19 231 25 L322 75 Q332 81 322 87 L231 137 Q220 143 209 137Z" />
      </defs>
      <rect width="440" height="260" fill="url(#grid)" />
      <g fill="none" stroke="currentColor" strokeWidth="1.5">
        <path d="M24 58H62L220 145L377 58H416M24 204H62L220 117L377 204H416M0 131H440" strokeDasharray="4 5" opacity=".7" />
        {[58,131,204].map(y => <g key={y}>
          <circle cx="62" cy={y} r="5" fill="currentColor" />
          <circle cx="377" cy={y} r="5" fill="currentColor" />
        </g>)}
        {[90,45,0].map(offset => (
          <g key={offset} transform={"translate(0 " + offset + ")"}>
            <use href="#layer" y="7" fill="#4431ad" fillOpacity=".78" />
            <use href="#layer" fill="url(#glass)" fillOpacity={offset ? .55 : 1} stroke="#c7ceff" />
            <path d="M185 111L160 97M152 93L142 87" stroke="white" strokeLinecap="round" />
          </g>
        ))}
      </g>
      <g transform="matrix(.78 .43 -.78 .43 220 35)">
        <svg x="11" width="86" height="108" viewBox="0 0 288 364">
          <image href="/assets/logo/agentleak-logo-white.svg" width="1514" height="364" />
        </svg>
      </g>
    </svg>
  )
}
