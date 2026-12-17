import { useLayoutEffect, useRef, useState } from "react"
import { createPortal } from "react-dom"

// Views sharing one grid slot, one shown at once; shown view's title bar
// holds buttons switching to others, so its own title stays only title
export function Tabs(props) {
  const {
    tabs = [],
    viewTypes,
    uuid,
    coordinationScopes,
    coordinationScopesBy,
    ...rest
  } = props
  const [active, setActive] = useState(0)
  const container = useRef(null)
  // Own element for buttons: title text update rewrites title element's
  // content, which deleted buttons portalled straight into it
  const [holder] = useState(() => document.createElement("span"))

  // Inner view remounts on switch, so its title element is found again
  useLayoutEffect(() => {
    const title = container.current?.querySelector('[class*="titleLeft"]')
    if (!title) return undefined
    const attach = () => {
      if (holder.parentNode !== title) title.append(holder)
    }
    attach()
    const observer = new MutationObserver(attach)
    observer.observe(title, { childList: true })
    return () => {
      observer.disconnect()
      holder.remove()
    }
  }, [active, holder])

  const tab = tabs[active]
  const Component = viewTypes?.find(
    (viewType) => viewType.name === tab?.component,
  )?.component

  const switches = tabs.map((other, index) =>
    index === active ? null : (
      <button
        key={other.label}
        type="button"
        className="clxpt-tab-switch"
        title={`Show ${other.label}`}
        aria-label={`Show ${other.label}`}
        // Label drawn by CSS: export file names come from title text
        data-clxpt-label={other.label}
        // Title bar is panel's drag handle
        onMouseDown={(event) => event.stopPropagation()}
        onClick={() => setActive(index)}
      />
    ),
  )

  // Inactive view unmounts: views measure their size only on mount and resize
  return (
    <div
      ref={container}
      style={{ display: "flex", flexDirection: "column", height: "100%" }}
    >
      {Component ? (
        <Component
          {...rest}
          {...tab.props}
          key={active}
          viewTypes={viewTypes}
          uuid={`${uuid}-${active}`}
          coordinationScopes={{
            ...coordinationScopes,
            ...tab.coordinationScopes,
          }}
          coordinationScopesBy={
            tab.coordinationScopesBy ?? coordinationScopesBy
          }
        />
      ) : null}
      {createPortal(switches, holder)}
    </div>
  )
}
