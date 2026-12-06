// SPDX-License-Identifier: MIT
export interface AdoptionPath {
  schema: 'org.ozma.adoption-path/1';
  provider: string;
  operation: string;
  requirements: readonly string[];
  effects: readonly string[];
  confirmation: string;
}

/** Immutable content key for a validated v1 path; order of reference sets is immaterial. */
export function adoptionPathRevision(path: AdoptionPath): string {
  return JSON.stringify([path.schema, path.provider, path.operation,
    [...path.requirements].sort(), [...path.effects].sort(), path.confirmation]);
}

/** Trusted assessments for one selected mesh, candidate incarnation and path. */
export interface AdoptionAssessment {
  scope: AdoptionScope;
  assessedAt: number;
  expiresAt: number;
  evidenceRefs: readonly string[];
  grantRef?: string;
  identified: boolean;
  setupAuthorized: boolean;
  membership: 'confirmed' | 'elsewhere' | 'unconfirmed';
  attempt: 'new' | 'uncertain' | 'in-progress';
  satisfied: ReadonlySet<string>;
}

/** Opaque references interpreted by the mesh's trusted assessment provider. */
export interface AdoptionScope {
  mesh: string;
  incarnation: string;
  pathRevision: string;
  provider: string;
  operation: string;
}

export type AdoptionDecision =
  | {status: 'waiting'; reason: 'evidence' | 'identify' | 'setup-grant' | 'transfer' | 'requirements'; missing?: string[]}
  | {status: 'confirmed' | 'reconcile' | 'ready'};

/** Pure planning step; ready never constitutes a grant or an execution receipt. */
export function assessAdoption(path: AdoptionPath, state: AdoptionAssessment, target: AdoptionScope, now: number): AdoptionDecision {
  if (adoptionPathRevision(path) !== target.pathRevision || path.provider !== target.provider || path.operation !== target.operation ||
      !(['mesh', 'incarnation', 'pathRevision', 'provider', 'operation'] as const)
        .every(key => target[key] && target[key] === state.scope[key]) ||
      ![now, state.assessedAt, state.expiresAt].every(Number.isFinite) ||
      now < state.assessedAt || now >= state.expiresAt || !state.evidenceRefs.length ||
      !state.evidenceRefs.every(ref => ref.length > 0)) return {status: 'waiting', reason: 'evidence'};
  if (!state.identified) return {status: 'waiting', reason: 'identify'};
  if (state.membership === 'confirmed') return {status: 'confirmed'};
  if (state.attempt !== 'new') return {status: 'reconcile'};
  if (state.membership === 'elsewhere') return {status: 'waiting', reason: 'transfer'};
  if (!state.setupAuthorized || !state.grantRef) return {status: 'waiting', reason: 'setup-grant'};
  const missing = path.requirements.filter(ref => !state.satisfied.has(ref));
  return missing.length ? {status: 'waiting', reason: 'requirements', missing} : {status: 'ready'};
}
