// Use figma_actions.py frame to supply a verified task and destination.
// Run in the authorized production file via the official use_figma tool.
const plan = null
if (!plan || !plan.file_key || plan.library_file_key === plan.file_key ||
    plan.file_key === "05gUNwjkjMts6RdEfBaWs8" ||
    !figma.fileKey || figma.fileKey !== plan.file_key) {
  throw new Error("Cannot verify the destination document. No frame created.")
}
const page = await figma.getNodeByIdAsync(plan.page_id)
if (page?.type !== "PAGE") throw new Error("Destination page unavailable")
await figma.setCurrentPageAsync(page)
if (plan.existing_frame) {
  const existing = await figma.getNodeByIdAsync(plan.existing_frame)
  if (existing?.type !== "FRAME") throw new Error("Missing registered revision Frame")
  let parent = existing.parent
  while (parent && parent.type !== "PAGE") {
    if (["INSTANCE", "COMPONENT", "COMPONENT_SET"].includes(parent.type)) throw new Error("Unsafe frame scope")
    parent = parent.parent
  }
  if (parent?.id !== page.id) throw new Error("Revision frame outside the registered Page")
  return { status: plan.read_only ? "read_only_base" : "edit_registered_frame", run_id: plan.run_id, file_key: figma.fileKey,
    page_id: page.id, frame_id: existing.id, createdNodeIds: [], mutatedNodeIds: [] }
}
const collisions = page.children.filter(node => node.name === plan.name)
if (collisions.length) {
  return { status: "inspect_existing", run_id: plan.run_id,
    existing: collisions.map(n => ({ id: n.id, name: n.name, type: n.type })) }
}
let source = null
if (plan.copied_from) {
  const from = plan.copied_from
  if (from.file_key !== plan.file_key || from.page_id !== page.id) throw new Error("Wrong base file or page")
  source = await figma.getNodeByIdAsync(from.frame_id)
  if (source?.type !== "FRAME" || !source.visible) throw new Error("Cannot verify the base Frame")
  let ancestor = source.parent
  while (ancestor && ancestor.type !== "PAGE") ancestor = ancestor.parent
  if (ancestor?.id !== page.id) throw new Error("Original base moved")
}
const [width, height] = plan.logical_size
const right = page.children.reduce((x, n) => Math.max(x, n.x + n.width), 0)
const frame = source ? source.clone() : figma.createAutoLayout("VERTICAL")
frame.name = plan.name
if (frame.parent?.id !== page.id) page.appendChild(frame)
frame.x = Math.ceil(right) + 100
frame.y = 0
if (frame.width !== width || frame.height !== height) frame.resize(width, height)
return { status: "created", run_id: plan.run_id, file_key: figma.fileKey, page_id: page.id,
  frame_id: frame.id, width: frame.width, height: frame.height,
  source_frame_id: source?.id ?? null, createdNodeIds: [frame.id], mutatedNodeIds: [frame.id] }
