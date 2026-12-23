const target = { file_key: "FILE_KEY", page_id: "PAGE_ID", frame_id: "FRAME_ID", offset: 0 }

// Set component_guard: true in target for new formal hybrid rounds.
const componentGuard = target.component_guard === true && !target.legacy

// Read only. The file shown in the MCP request remains the source of truth if
// the Plugin API does not expose figma.fileKey.
const runtimeFileKey = figma.fileKey
if (runtimeFileKey && runtimeFileKey !== target.file_key) {
  throw new Error("The requested Figma file does not match the capture target")
}
const page = await figma.getNodeByIdAsync(target.page_id)
if (page?.type !== "PAGE") throw new Error("Could not resolve the expected Figma page")
await figma.setCurrentPageAsync(page)
figma.skipInvisibleInstanceChildren = false

const frame = await figma.getNodeByIdAsync(target.frame_id)
if (frame?.type !== "FRAME" && !(target.allow_component === true && frame?.type === "COMPONENT")) {
  throw new Error("Could not resolve the expected Figma frame")
}
const outerTransforms = []
let ancestor = frame.parent
let frameVisible = frame.visible && frame.opacity > 0
while (ancestor && ancestor.type !== "PAGE") {
  frameVisible = frameVisible && ancestor.visible !== false && ancestor.opacity !== 0
  if (componentGuard && "absoluteTransform" in ancestor) {
    outerTransforms.push({ id: ancestor.id, type: ancestor.type, absolute_linear: readGeometry(ancestor).absolute_linear })
  }
  ancestor = ancestor.parent
}
if (ancestor?.id !== page.id) throw new Error("The frame does not belong to the expected page")

const entries = []
function collect(parent) {
  if (!("children" in parent)) return
  for (const child of parent.children) {
    entries.push({ node: child, parentId: parent.id })
    collect(child)
  }
}
collect(frame)
if (!Number.isInteger(target.offset) || target.offset < 0 || target.offset > entries.length ||
    (entries.length > 0 && target.offset === entries.length)) {
  throw new Error("Invalid snapshot offset")
}

function properties(node, fields) {
  const out = {}
  for (const field of fields) {
    if (field in node) {
      const value = node[field]
      if (value !== undefined && typeof value !== "symbol") out[field] = value
    }
  }
  return out
}

function paints(node) {
  if (!("fills" in node) || !Array.isArray(node.fills)) return []
  return node.fills
}

function hasImage(node) {
  return paints(node).some(paint => paint.visible !== false && paint.type === "IMAGE" && paint.opacity !== 0)
}

const visualFields = [
  "fills", "strokes", "effects", "strokeWeight", "dashPattern", "fillStyleId", "strokeStyleId", "effectStyleId",
  "cornerRadius", "topLeftRadius", "topRightRadius", "bottomLeftRadius", "bottomRightRadius", "cornerSmoothing",
  "clipsContent", "blendMode", "opacity", "isMask", "maskType", "overflowDirection", "boundVariables",
  "explicitVariableModes",
]
const layoutFields = [
  "layoutMode", "layoutSizingHorizontal", "layoutSizingVertical", "layoutPositioning", "constraints",
  "minWidth", "minHeight", "maxWidth", "maxHeight", "paddingTop", "paddingRight", "paddingBottom", "paddingLeft",
  "itemSpacing", "counterAxisSpacing", "primaryAxisAlignItems", "counterAxisAlignItems", "layoutWrap",
  "itemReverseZIndex",
]
const textFields = [
  "fontName", "fontSize", "lineHeight", "letterSpacing", "textStyleId", "fillStyleId", "fills", "boundVariables",
  "textDecoration", "textCase", "listOptions", "indentation",
]

const [[a, b, tx], [c, d, ty]] = frame.absoluteTransform
const determinant = a * d - b * c
if (!Number.isFinite(determinant) || determinant === 0) throw new Error("Invalid frame transform")
function readGeometry(node) {
  const [[a, b], [c, d]] = node.absoluteTransform
  const box = node.absoluteBoundingBox
  return {
    absolute_linear: [a, b, c, d],
    absolute_bounds: box ? [box.x, box.y, box.width, box.height] : null,
  }
}

function position(node) {
  const [[, , x], [, , y]] = node.absoluteTransform
  return [(d * (x - tx) - b * (y - ty)) / determinant, (a * (y - ty) - c * (x - tx)) / determinant]
}

const styleKeys = new Map()
const variables = new Map()
async function styleKey(id) {
  if (typeof id !== "string" || !id) return null
  if (!styleKeys.has(id)) {
    styleKeys.set(id, figma.getStyleByIdAsync(id).then(style => style?.key ?? null).catch(() => null))
  }
  return styleKeys.get(id)
}

function collectAliases(value, ids) {
  if (!value || typeof value !== "object") return
  if (value.type === "VARIABLE_ALIAS" && typeof value.id === "string") {
    ids.add(value.id)
    return
  }
  for (const child of Object.values(value)) collectAliases(child, ids)
}

async function resolveVariables(node, aliases) {
  const result = {}
  for (const id of aliases) {
    if (!variables.has(id)) variables.set(id, figma.variables.getVariableByIdAsync(id).catch(() => null))
    const variable = await variables.get(id)
    if (!variable) {
      result[id] = null
      continue
    }
    let resolved = null
    try {
      resolved = variable.resolveForConsumer(node)
    } catch (_) {
      // Preserve the variable identity when the consumer mode is unavailable.
    }
    result[id] = { key: variable.key, name: variable.name, resolved }
  }
  return result
}

async function capture({ node, parentId }) {
  const [x, y] = position(node)
  const record = {
    id: node.id,
    parent_id: parentId,
    name: node.name,
    type: node.type,
    visible: node.visible,
    x,
    y,
    width: node.width,
    height: node.height,
    rotation: node.rotation,
    ...properties(node, visualFields),
    ...properties(node, layoutFields),
    ...(componentGuard ? readGeometry(node) : {}),
  }
  record.has_image = hasImage(node)
  // Source suffixes are only comparable within the matched ancestor instance.
  // A previously signed capture can request its original field set for replay.
  if (!target.legacy) {
    record.source_node_id = node.id.split(";").pop()
    record.detached = Boolean("detachedInfo" in node && node.detachedInfo)
  }
  record.bound_variables = record.boundVariables ?? {}
  delete record.boundVariables

  const aliases = new Set()
  collectAliases(record.bound_variables, aliases)
  if (node.type === "TEXT") {
    record.text = node.characters
    record.text_style_id = typeof node.textStyleId === "string" ? node.textStyleId : null
    record.text_style_key = await styleKey(record.text_style_id)
    record.text_ranges = []
    for (const part of node.getStyledTextSegments(textFields)) {
      record.text_ranges.push({ ...part, styleKey: await styleKey(part.textStyleId) })
      collectAliases(part.boundVariables, aliases)
      if (componentGuard) collectAliases(part.fills, aliases)
    }
    record.text_truncation = node.textTruncation
    record.text_auto_resize = node.textAutoResize
    record.text_align_horizontal = node.textAlignHorizontal
    record.text_align_vertical = node.textAlignVertical
    record.max_lines = node.maxLines
  }
  if (node.type === "INSTANCE") {
    const main = await node.getMainComponentAsync()
    record.main_key = main?.key ?? null
    record.main_component_id = main?.id ?? null
    record.main_family = main?.parent?.type === "COMPONENT_SET" ? main.parent.name : null
    record.family_key = main?.parent?.type === "COMPONENT_SET" ? main.parent.key : null
    record.variant = main?.name ?? null
    if (!target.legacy) record.main_family_id = main?.parent?.type === "COMPONENT_SET"
      ? main.parent.id : main?.id ?? null
    record.scale_factor = node.scaleFactor
    record.component_properties = node.componentProperties
    record.overrides = node.overrides
  }
  if (aliases.size) record.variables = await resolveVariables(node, aliases)
  return record
}

function utf8Bytes(value) {
  let bytes = 0
  for (const scalar of JSON.stringify(value)) {
    const cp = scalar.codePointAt(0)
    bytes += cp < 0x80 ? 1 : cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4
  }
  return bytes
}

const result = {
  file_key: runtimeFileKey || target.file_key,
  file_key_verified_in_canvas: Boolean(runtimeFileKey),
  page_id: page.id,
  frame_id: frame.id,
  frame_type: frame.type,
  frame_name: frame.name,
  frame_visible: frameVisible,
  width: frame.width,
  height: frame.height,
  frame_properties: {
    ...properties(frame, visualFields), ...properties(frame, layoutFields), has_image: hasImage(frame),
    ...(componentGuard ? readGeometry(frame) : {}),
  },
  ...(componentGuard ? { component_guard: 1, outer_transforms: outerTransforms } : {}),
  offset: target.offset,
  total: entries.length,
  next_offset: null,
  nodes: [],
}
if (entries.length <= 320) result.node_ids = entries.map(entry => entry.node.id)

const budget = 36000
let used = utf8Bytes(result)
let index = target.offset
while (index < entries.length) {
  const record = await capture(entries[index])
  const size = 1 + utf8Bytes(record)
  if (used + size > budget) break
  result.nodes.push(record)
  used += size
  index++
}
if (index === target.offset && index < entries.length) {
  throw new Error("One Figma node exceeds the capture limit. Read it separately before auditing.")
}
result.next_offset = index < entries.length ? index : null
return result
