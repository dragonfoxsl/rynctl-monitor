import { options } from 'preact';

// Preact 11 no longer adds "px" to numeric inline styles, which this app uses
// throughout. Restore it for every property that takes a length.
const UNITLESS = /^(?:flex|flexGrow|flexShrink|fontWeight|gridColumn|gridRow|lineHeight|opacity|order|zIndex|zoom)$/;

const previous = options.vnode;
options.vnode = (vnode) => {
  const style = typeof vnode.type === 'string' && vnode.props.style;
  if (style && typeof style === 'object') {
    vnode.props.style = Object.fromEntries(Object.entries(style).map(([name, value]) => [
      name,
      typeof value === 'number' && value !== 0 && !UNITLESS.test(name) ? `${value}px` : value,
    ]));
  }
  if (previous) previous(vnode);
};
