// `react/jsx-runtime` for third-party components, built on the shell's React.
//
// Libraries compiled with the automatic JSX runtime import `react/jsx-runtime`,
// which the shell does not share as a global. Bundling React's own copy would
// tie the bundle to one React release; this shim maps the two calls onto the
// shell's `createElement` instead (vite.ui.config.ts aliases the import here).
// `createElement(type, props)` keeps `props.children` when no child arguments
// follow, and takes `key` and `ref` out of `props` as usual. `jsxs` marks a
// static child list: it is spread into arguments, as JSX would, so React does
// not ask for keys on it.
import React from 'react'

type Props = Record<string, unknown> | null

export const Fragment = React.Fragment

export function jsx(type: React.ElementType, props: Props, key?: React.Key): React.ReactElement {
  return React.createElement(type, key === undefined ? props : { ...props, key })
}

export function jsxs(type: React.ElementType, props: Props, key?: React.Key): React.ReactElement {
  const { children, ...rest } = props ?? {}
  const own = key === undefined ? rest : { ...rest, key }
  return Array.isArray(children)
    ? React.createElement(type, own, ...(children as React.ReactNode[]))
    : React.createElement(type, key === undefined ? props : { ...props, key })
}
