// SPDX-License-Identifier: MIT
export interface AdoptionPathHint {
  provider: string;
  operation: string;
}

export interface DetectionProfile {
  schema: 'org.ozma.detection-profile/1';
  id: string;
  revision: string;
  rules: readonly {
    signal: string;
    match: Readonly<Record<string, {op: 'equals' | 'prefix'; value: string}>>;
    path: AdoptionPathHint;
  }[];
}

export interface DetectionObservation {
  signal: string;
  observer: string;
  scope: string;
  sourceRef: string;
  observedAt: number;
  expiresAt: number;
  attributes: Readonly<Record<string, unknown>>;
}

/** Filter a scoped observation against a validated profile; matches are only path hints. */
export function detectAdoptionPaths(profile: DetectionProfile, observation: DetectionObservation, now: number): AdoptionPathHint[] {
  const {signal, observedAt, expiresAt, attributes} = observation;
  if (!observation.observer || !observation.scope || !observation.sourceRef ||
      ![now, observedAt, expiresAt].every(Number.isFinite) || now < observedAt || now >= expiresAt) return [];

  const matches: AdoptionPathHint[] = [];
  for (const rule of profile.rules) {
    if (rule.signal !== signal || !Object.entries(rule.match).every(([name, {op, value}]) => {
      const observed = Object.hasOwn(attributes, name) ? attributes[name] : undefined;
      return typeof observed === 'string' && (op === 'equals' ? observed === value : observed.startsWith(value));
    })) continue;
    if (!matches.some(path => path.provider === rule.path.provider && path.operation === rule.path.operation)) {
      matches.push({...rule.path});
    }
  }
  return matches;
}
