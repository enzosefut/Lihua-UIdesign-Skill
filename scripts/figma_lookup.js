// Replace the request with this run's ID, configured source file key, and candidate node IDs.
// Execute in that source file with official Figma MCP use_figma and skillNames="figma-use".
const request = {run_id: "REPLACE_RUN_ID", file_key: "05gUNwjkjMts6RdEfBaWs8", node_ids: ["36:301"], part: 0};
const sourceFileKey = figma.fileKey || null;
if (sourceFileKey && sourceFileKey !== request.file_key) {
  throw new Error("The resolved Figma file key is different from the configured source");
}

const styles = new Map();
const variables = new Map();
const fields = [
  "x", "y", "width", "height", "visible", "layoutMode", "layoutSizingHorizontal",
  "layoutSizingVertical", "minWidth", "maxWidth", "minHeight", "maxHeight",
  "constraints", "layoutPositioning", "primaryAxisAlignItems", "counterAxisAlignItems",
  "itemSpacing", "counterAxisSpacing", "paddingTop", "paddingRight", "paddingBottom",
  "paddingLeft", "cornerRadius", "topLeftRadius", "topRightRadius", "bottomLeftRadius",
  "bottomRightRadius", "fills", "strokes", "strokeWeight", "opacity", "effects",
  "fillStyleId", "strokeStyleId", "effectStyleId", "boundVariables",
  "componentPropertyReferences",
  "clipsContent", "overflowDirection", "maxLines", "textTruncation", "textAutoResize",
];
const textFields = [
  "fontName", "fontSize", "fontWeight", "lineHeight", "letterSpacing", "textStyleId",
  "fills", "fillStyleId", "boundVariables",
];

function readFields(node, names) {
  return Object.fromEntries(names.filter(key => key in node && node[key] !== figma.mixed)
    .map(key => [key, node[key]]));
}

function getStyle(id) {
  if (!styles.has(id)) styles.set(id, figma.getStyleByIdAsync(id).catch(() => null));
  return styles.get(id);
}

function getVariable(id) {
  if (!variables.has(id)) variables.set(id, figma.variables.getVariableByIdAsync(id).catch(() => null));
  return variables.get(id);
}

function collectAliases(value, ids) {
  if (!value || typeof value !== "object") return;
  if (value.type === "VARIABLE_ALIAS" && typeof value.id === "string") {
    ids.add(value.id);
    return;
  }
  for (const child of Object.values(value)) collectAliases(child, ids);
}

async function describe(node, textSlots, path = [], parentVisible = true) {
  const visible = parentVisible && node.visible !== false && node.opacity !== 0;
  const row = {id: node.id, name: node.name, type: node.type, ...readFields(node, fields)};
  if (node.type === "INSTANCE") {
    const source = await node.getMainComponentAsync();
    row.main_component = source ? {id: source.id, key: source.key, name: source.name} : null;
    row.scale_factor = node.scaleFactor;
    row.properties = node.componentProperties;
  }
  const ids = new Set();
  collectAliases(row.boundVariables, ids);
  if (node.type === "TEXT") {
    const segments = node.getStyledTextSegments(textFields);
    for (const segment of segments) {
      const id = segment.textStyleId;
      const style = id ? await getStyle(id) : null;
      textSlots.push({
        ...segment, id: node.id, visible, path: [...path, node.name],
        style: style ? {id: style.id, key: style.key, name: style.name} : null,
      });
      collectAliases(segment.boundVariables, ids);
    }
  }
  if (ids.size) {
    row.variables = {};
    for (const id of ids) {
      const variable = await getVariable(id);
      let resolved = null;
      if (variable) {
        try {
          resolved = variable.resolveForConsumer(node);
        } catch (_) {
          // Keep the alias and variable identity when Figma cannot resolve the consumer's mode.
        }
      }
      row.variables[id] = variable ? {name: variable.name, key: variable.key, resolved} : null;
    }
  }
  if ("children" in node) {
    row.children = [];
    for (const child of node.children) {
      row.children.push(await describe(child, textSlots, [...path, node.name], visible));
    }
  }
  return row;
}

figma.skipInvisibleInstanceChildren = false;
const components = [];
const unresolved = [];
for (const id of request.node_ids) {
  const node = await figma.getNodeByIdAsync(id);
  if (!node || node.type !== "COMPONENT" || node.remote || !node.key) {
    unresolved.push(id);
    continue;
  }
  const family = node.parent?.type === "COMPONENT_SET" ? node.parent : node;
  const textSlots = [];
  const attributes = await describe(node, textSlots);
  components.push({
    id, key: node.key, family: family.name, family_id: family.id, family_key: family.key,
    variant: node.name, logical_size: [node.width, node.height],
    properties: node.variantProperties || {}, property_definitions: family.componentPropertyDefinitions,
    description: node.description || family.description, text_slots: textSlots, attributes,
  });
}

const info = {
  run_id: request.run_id, requested_file_key: request.file_key, source_file_key: sourceFileKey,
  read_at: new Date().toISOString(), node_ids: request.node_ids, unresolved,
};
const full = {...info, components};
const utf8 = text => encodeURIComponent(text).replace(/%([A-F0-9]{2})/gi,
  (_, hex) => String.fromCharCode(parseInt(hex, 16)));
const part = request.part ?? 0;
if (utf8(JSON.stringify(full)).length <= 38000) {
  if (part !== 0) throw new Error("Component size changed. Read again from part 0.");
  return full;
}
if (request.node_ids.length !== 1 || components.length !== 1) {
  throw new Error("Split the query into smaller groups of node IDs.");
}

// Keep every property of a large component. Limit actual escaped response bytes.
// A whole-payload CRC catches accidental mixing of parts if Figma changes between reads.
const payload = JSON.stringify(components[0]);
let crc = -1;
for (const byte of utf8(payload)) {
  crc ^= byte.charCodeAt(0);
  for (let bit = 0; bit < 8; ++bit) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
}
const pieces = [];
function split(text) {
  if (utf8(JSON.stringify(text)).length <= 36000) {
    pieces.push(text);
    return;
  }
  let mid = Math.floor(text.length / 2);
  if (text.charCodeAt(mid) >= 0xdc00 && text.charCodeAt(mid) <= 0xdfff) mid++;
  split(text.slice(0, mid));
  split(text.slice(mid));
}
split(payload);
if (!Number.isInteger(part) || part < 0 || part >= pieces.length) throw new Error("Invalid part");
return {...info, component_part: {
  index: part, count: pieces.length, crc32: (~crc) >>> 0, data: pieces[part],
  next_part: part + 1 < pieces.length ? part + 1 : null,
}};
