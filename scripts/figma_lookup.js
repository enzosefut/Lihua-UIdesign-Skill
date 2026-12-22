// Replace the request with this run's ID, configured source file key, and candidate node IDs.
// Execute in that source file with official Figma MCP use_figma and skillNames="figma-use".
const request = {run_id: "REPLACE_RUN_ID", file_key: "GnNgslwynLHcG55RRlDcmw", node_ids: ["36:301"]};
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

async function describe(node, textSlots, path = []) {
  const row = {id: node.id, name: node.name, type: node.type, ...readFields(node, fields)};
  if (node.type === "INSTANCE") {
    const source = await node.getMainComponentAsync();
    row.main_component = source ? {id: source.id, key: source.key, name: source.name} : null;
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
        ...segment, id: node.id, path: [...path, node.name],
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
      row.children.push(await describe(child, textSlots, [...path, node.name]));
    }
  }
  return row;
}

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

return {
  run_id: request.run_id, requested_file_key: request.file_key, source_file_key: sourceFileKey,
  read_at: new Date().toISOString(), node_ids: request.node_ids, components, unresolved,
};
