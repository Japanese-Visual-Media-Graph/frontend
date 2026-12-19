let nodeData = {}

let predicates_by_type = {}
let backlinks_by_type = {}

function applicationUrl(path, params) {
   return `${path}?${new URLSearchParams(params).toString()}`
}

function parseJsonResponse(response) {
   if (!response.ok) {
      throw new Error(`Request failed: ${response.status}`)
   }
   return response.json()
}

function requireSuccess(response) {
   if (!response.ok) {
      throw new Error(`Request failed: ${response.status}`)
   }
   return response
}


function generateId(prefix) {
   return prefix + '-' + Date.now()//.toString(36) //+ Math.random().toString(36)
}

function getDefaultColors() {
   return { backgroundColor: "#888888", textColor: "#ffffff", borderColor: "#000000" }
}

// Initialize Cytoscape
var cy = cytoscape({
   container: document.getElementById('cy'),
   style: [
      {
         selector: 'node',
         style: {
            'shape': 'roundrectangle', // Rounded rectangle shape
            'content': (node) => {
               if (node.data("name")) {
                  return node.data("name")
               } else {
                  return node.data('label')
               }
            }, // Display the name or label
            'text-valign': 'center', // Center the text vertically
            'text-halign': 'center', // Center the text horizontally
            'width': (node) => {
               const canvas = new OffscreenCanvas(0, 0)
               const context = canvas.getContext('2d')
               const metrics = context.measureText(node.data('label'))
               return metrics.width
            }, // Node width adjusts to the text
            'height': '10px', // Node height adjusts to the text
            'padding': '20px', // Add padding around the text
            'background-color': "data(backgroundColor)",
            'border-color': 'data(borderColor)',
            'border-width': '3',
            'color': 'data(textColor)',
            'font-size': '14px',
            'text-wrap': "wrap"
         }
      },
      {
         selector: 'edge',
         style: {
            'curve-style': 'bezier', // Specifies the Bézier curve
            'target-arrow-shape': 'triangle', // Adds a triangular arrow at the target
            'width': 3, // Edge line width
            'content': 'data(label)',
            'text-rotation': 'autorotate', // Align text with the edge
            'text-margin-y': -10, // Moves text slightly above the edge
            'color': "#888"
         }
      },
      {
         selector: ':selected',
         style: {
            "outline-width": 3,
            "outline-color": "rgb(1,105,217)"
         }
      },
      {
         selector: 'node.gephinode',
         style: {
            'border-color': 'yellow',
            'border-width': 4
         }
      },
      {
         selector: 'node.gephiedge',
         style: {
            'border-color': 'green',
            'border-width': 4
         }
      },
      {
         selector: 'node.hovered',
         style: {
            'border-color': 'orange',
            'border-width': 4
         }
      },

   ],
   minZoom: 0.2,
   maxZoom: 3,
   //      wheelSensitivity: 0.2
})


function updateType(node, type) {
   let changeConfirmed = false
   if (node.data('type') != undefined) {
      changeConfirmed = window.confirm("Changing the type of this node will remove all connected nodes!")
   } else {
      changeConfirmed = true
   }

   if (changeConfirmed) {
      node.data("type", type.type)
      node.data("label", type.label)
      node.data("graph", type.graph)
      node.data("graphLabel", type.graphLabel)
      node.data('filter', type.filter)

      const res = cy.elements().bfs({ root: node })

      // change type, delete all connected nodes
      if (res.path.length > 1) {
         for (const item of res.path) {
            if (item != node) {
               item.remove()
            }
         }
      }
   }
}


function addConnectedNode(oldNode, predicate, backlink) {
   let offset = 200 + Math.floor(Math.random() * 81) - 40
   let typeUri = predicate.range
   let nodeLabel = predicate.range_label
   if (backlink) {
      offset = offset * -1
      typeUri = predicate.domain
      nodeLabel = predicate.domain_label
   }

   const oldPosition = oldNode.position()

   const newPosition = {
      x: oldPosition.x + offset,
      y: oldPosition.y + Math.floor(Math.random() * 31) - 15
   }

   const newNodeId = generateId("node")
   const newEdgeId = generateId("edge")
   const nodeData = createEmptyNodeData(newNodeId, nodeLabel, typeUri)

   cy.add({
      group: 'nodes',
      data: nodeData,
      position: newPosition
   })

   let source_node_id = oldNode.id()
   let target_node_id = newNodeId

   if (backlink) {
      source_node_id = newNodeId
      target_node_id = oldNode.id()
   }

   cy.add({
      group: 'edges',
      data: {
         id: newEdgeId,
         source: source_node_id,
         target: target_node_id,
         label: predicate.label,
         type: predicate.pred
      }
   })
   
}

function clearTable() {
   const infoDiv = document.querySelector("div.info")
   Array.from(infoDiv.children).forEach(element => {
      element.remove()
   })
}


const nodeTables = {}

function appendUriLink(parent, value) {
   const link = document.createElement("a")
   const uri = String(value)
   link.textContent = uri
   try {
      const parsed = new URL(uri, window.location.origin)
      if (["http:", "https:"].includes(parsed.protocol)) {
         link.href = parsed.href
      }
   } catch (_) {
      // Keep the text visible without creating a clickable unsafe link.
   }
   parent.appendChild(link)
}

function appendContextSummary(parent, result) {
   for (const [label, key] of [
      ["Entities", "all_entities"],
      ["with predicates", "entities_with_predicates"],
      ["with filters", "entities_with_applied_filters"],
   ]) {
      const item = document.createElement("li")
      item.textContent = `${label}: ${String(result[key] ?? "")}`
      parent.appendChild(item)
   }
}

function updateTable(node) {
   clearTable()
   const infoDiv = document.querySelector("div.info")
   if (node.id() in nodeTables) {
      infoDiv.appendChild(nodeTables[node.id()]["table"])
      infoDiv.appendChild(nodeTables[node.id()]["filter"])
   } else {
      const infoTable = document.createElement("table")
      const thead = document.createElement("thead")
      infoTable.appendChild(thead)
      const attributeHeader = document.createElement("th")
      attributeHeader.textContent = "Attribute"
      const valueHeader = document.createElement("th")
      valueHeader.textContent = "Value"
      thead.append(attributeHeader, valueHeader)
      infoDiv.appendChild(infoTable)

      const tbody = document.createElement("tbody")
      infoTable.appendChild(tbody)
      const filterDiv = document.createElement("div")
      infoDiv.appendChild(filterDiv)

      nodeTables[node.id()] = {"table": infoTable, "filter": filterDiv}

      const nodeData = node.data()
      for (const key in nodeData) {
         if (key === "gephinode" || key === "gephiedge"){
            continue
         }
         if (nodeData.hasOwnProperty(key)) {
            const row = document.createElement('tr')
            const cellKey = document.createElement('td')
            const cellValue = document.createElement('td')
            cellKey.textContent = key

            if (key == "backgroundColor") {
               const colorInput = document.createElement("input")
               colorInput.type = "color"
               colorInput.value = nodeData.backgroundColor
               cellValue.appendChild(colorInput)
               colorInput.addEventListener('input', (event) => {
                  nodeData.backgroundColor = event.target.value
                  cy.updateStyle()
               })
            } else if (key == "borderColor") {
               const colorInput = document.createElement("input")
               colorInput.type = "color"
               colorInput.value = nodeData.borderColor
               cellValue.appendChild(colorInput)
               colorInput.addEventListener('input', (event) => {
                  nodeData.borderColor = event.target.value
                  cy.updateStyle()
               })
            } else if (key == "textColor") {
               const colorInput = document.createElement("input")
               colorInput.type = "color"
               colorInput.value = nodeData.textColor
               cellValue.appendChild(colorInput)
               colorInput.addEventListener('input', (event) => {
                  nodeData.textColor = event.target.value
                  cy.updateStyle()
               })
            } else if (key == "name") {
               const nameInput = document.createElement("input")
               nameInput.type = "text"
               nameInput.value = nodeData.name
               cellValue.appendChild(nameInput)
               nameInput.addEventListener('input', (event) => {
                  nodeData.name = event.target.value

                  const canvas = new OffscreenCanvas(0, 0)
                  const context = canvas.getContext('2d')

                  if (event.target.value.length > 0) {
                     var metrics = context.measureText(event.target.value)
                  } else {
                     var metrics = context.measureText(node.data("label"))
                  }
                  node.style("width", metrics.width)

                  cy.updateStyle()
               })
            } else if (key == "filter") {
               continue
            } else {
               cellValue.textContent = nodeData[key]
            }

            row.appendChild(cellKey)
            row.appendChild(cellValue)
            tbody.appendChild(row)
         }
      }

      createSubList(filterDiv, node.data('type'), node.data('filter'))
   }
}

cy.on('tap', 'node', function (event) {
   const node = event.target
   if (node.length != 1) {
      clearTable()
   } else {
      updateTable(node)
   }
})

cy.on('tap', function (evt) {
   if (evt.target === cy) {
      clearTable()
   }
})

function createLoadingBar() {
   const resultDiv = document.getElementById("results")
   resultDiv.innerHTML = ""
   const divLoad = document.createElement("div")
   divLoad.classList.add("tableload")
   resultDiv.appendChild(divLoad)
   return divLoad
}

function displayResultError(){
   document.getElementById("results").textContent = "Could not load results!"
}


var contextMenu = cy.contextMenus({
   menuItemClasses: ["cytoscape-context-menu-item"],
   contextMenuClasses: ["cytoscape-context-menu"],
   submenuIndicator: { src: '/static/jvmg/submenu-indicator-default.svg', width: 12, height: 12 },
   menuItems: [
      {
         id: 'createNode',
         content: 'create Node',
         tooltipText: 'Create a new Node without any connections.',
         coreAsWell: true,
         onClickFunction: function (event) {
            createNode(event.position)
         },
         hasTrailingDivider: true,
      },
      // {
      //    id: 'union',
      //    content: 'union',
      //    tooltipText: 'adds a union node.',
      //    selector: 'node',
      //    onClickFunction: function (event) {
      //       addUnionNode(event.target)
      //    },
      //    hasTrailingDivider: true,
      // }, 
      {
         id: 'remove',
         content: '❌ remove',
         tooltipText: 'remove',
         selector: 'node, edge',
         onClickFunction: function (event) {
            const selectedNodes = cy.elements('node:selected')
            if (!(selectedNodes.includes(event.target))) {
               event.target.remove()
            } else {
               for (const node of selectedNodes) {
                  node.remove()
               }
            }
         },
         hasTrailingDivider: true
      },
      {
         id: 'addEdge',
         content: 'add edge',
         tooltipText: 'adds an edge between the same two nodes',
         selector: 'edge',
         submenu: [],
         hasTrailingDivider: true
      },
      {
         id: 'types',
         content: 'Choose type',
         tooltipText: 'This node represents a type like Character or Work. Choose a type to see available predicates, backlinks and filter options.',
         selector: 'node',
         hasTrailingDivider: true,
         submenu: []
      },
      {
         id: 'execute',
         content: 'Execute query',
         selector: 'node',
         hasTrailingDivider: true,
         submenu: [
            {
               id: 'select',
               content: 'select',
               tooltipText: 'Executes a select query and returns a table',
               selector: 'node',
               onClickFunction: function (event) {
                  updateQueryList()
                  const divLoad = createLoadingBar()

                  const nodes = {}
                  getGraphFor(event.target, nodes)
                  const query = {}
                  query.queryType = "select"
                  query.nodes = nodes
                  query.main = event.target.data("id")

                  fetch("/applications/sparql_builder_graph", {
                     method: "POST",
                     headers: {
                        "Content-Type": "application/json"
                     },
                     body: JSON.stringify(query)
                  })
                     .then(parseJsonResponse)
                     .then(result => {
                        createTable(result)
                        divLoad.remove()
                     })
                     .catch(error => {
                        console.error("Error:", error)
                        divLoad.remove()
                        displayResultError()
                     })
               },
            },
            {
               id: 'selectqueryonly',
               content: 'select query only',
               tooltipText: 'Generates the query without return any results',
               selector: 'node',
               onClickFunction: function (event) {
                  updateQueryList()
                  const divLoad = createLoadingBar()

                  const nodes = {}
                  getGraphFor(event.target, nodes)
                  const query = {}
                  query.queryType = "selectqueryonly"
                  query.nodes = nodes
                  query.main = event.target.data("id")

                  fetch("/applications/sparql_builder_graph", {
                     method: "POST",
                     headers: {
                        "Content-Type": "application/json"
                     },
                     body: JSON.stringify(query)
                  })
                     .then(parseJsonResponse)
                     .then(result => {
                        displayQuery(result["query"])
                        divLoad.remove()
                     })
                     .catch(error => {
                        console.error("Error:", error)
                        divLoad.remove()
                        displayResultError()
                     })
               },
            },
            {
               id: 'construct',
               content: 'construct',
               tooltipText: 'executes a construct query and returns a graph (ttl-file)',
               selector: 'node',
               onClickFunction: function (event) {
                  updateQueryList()
                  const divLoad = createLoadingBar()

                  const nodes = {}
                  getGraphFor(event.target, nodes)
                  const query = {}
                  query.queryType = "construct"
                  query.nodes = nodes
                  query.main = event.target.data("id")

                  fetch("/applications/sparql_builder_graph", {
                     method: "POST",
                     headers: {
                        "Content-Type": "application/json"
                     },
                     body: JSON.stringify(query)
                  })
                     .then(requireSuccess)
                     .then(response => response.text())
                     .then(text => {
                        const blob = new Blob([text], { type: "text/plain" })
                        const link = document.createElement("a")
                        link.href = URL.createObjectURL(blob)
                        link.download = "result.ttl"
                        link.click()
                        URL.revokeObjectURL(link.href)
                        divLoad.remove()
                     })
                     .catch(error => {
                        console.error("Error:", error)
                        divLoad.remove()
                        displayResultError()
                     })
               },
            },
            {
               id: 'constructqueryonly',
               content: 'construct query only',
               tooltipText: 'Generates the query without return any results',
               selector: 'node',
               onClickFunction: function (event) {
                  updateQueryList()
                  const divLoad = createLoadingBar()

                  const nodes = {}
                  getGraphFor(event.target, nodes)
                  const query = {}
                  query.queryType = "constructqueryonly"
                  query.nodes = nodes
                  query.main = event.target.data("id")

                  fetch("/applications/sparql_builder_graph", {
                     method: "POST",
                     headers: {
                        "Content-Type": "application/json"
                     },
                     body: JSON.stringify(query)
                  })
                     .then(parseJsonResponse)
                     .then(result => {
                        displayQuery(result["query"])
                        divLoad.remove()
                     })
                     .catch(error => {
                        console.error("Error:", error)
                        divLoad.remove()
                        displayResultError()
                     })
               },
            },
            {
               id: 'gephi',
               content: 'gephi graph',
               selector: 'node',
               submenu: [
                  {
                     id: "gephinode",
                     content: "export node as Gephi node",
                     onClickFunction: function (event) {
                        const queryNodes = cy.elements().bfs({ root: event.target })
                        for (const node of queryNodes.path) {
                           delete node.data().gephinode
                           node.removeClass("gephinode")
                        }

                        event.target.data("gephinode", true)
                        event.target.addClass("gephinode")
                     }
                  },
                  {
                     id: "gephiedge",
                     content: "export node as Gephi edge",
                     onClickFunction: function (event) {
                        const queryNodes = cy.elements().bfs({ root: event.target })
                        for (const node of queryNodes.path) {
                           delete node.data().gephiedge
                           node.removeClass("gephiedge")
                        }

                        event.target.data("gephiedge", true)
                        event.target.addClass("gephiedge")
                     }
                  },
                  {
                     id: 'execute_id',
                     content: "create Gephi graph",
                     onClickFunction: function (event) {
                        updateQueryList()
                        const divLoad = createLoadingBar()
                        const nodes = {}
                        getGraphFor(event.target, nodes)
                        const query = {}
                        query.queryType = "gephi"
                        query.nodes = nodes
                        query.main = event.target.data("id")

                        fetch("/applications/sparql_builder_graph", {
                           method: "POST",
                           headers: {
                              "Content-Type": "application/json"
                           },
                           body: JSON.stringify(query)
                        })
                           .then(requireSuccess)
                           .then(response => response.blob())
                           .then(blob => {
                              const link = document.createElement("a")
                              link.href = URL.createObjectURL(blob)
                              link.download = "gephi.zip"
                              link.click()
                              URL.revokeObjectURL(link.href)
                              divLoad.remove()

                           })
                           .catch(error => {
                              console.error("Error:", error)
                              divLoad.remove()
                              displayResultError()
                           })
                     }
                  }
               ]
               ,
            },
            {
               id: 'entities',
               content: 'entity tables',
               tooltipText: 'returns a table for each type of entity from the query',
               selector: 'node',
               onClickFunction: function (event) {
                  updateQueryList()
                  const divLoad = createLoadingBar()
                  const nodes = {}
                  getGraphFor(event.target, nodes)
                  const query = {}
                  query.queryType = "entities"
                  query.nodes = nodes
                  query.main = event.target.data("id")

                  fetch("/applications/sparql_builder_graph", {
                     method: "POST",
                     headers: {
                        "Content-Type": "application/json"
                     },
                     body: JSON.stringify(query)
                  })
                     .then(requireSuccess)
                     .then(response => response.blob())
                     .then(blob => {
                        const link = document.createElement("a")
                        link.href = URL.createObjectURL(blob)
                        link.download = "entities.zip"
                        link.click()
                        URL.revokeObjectURL(link.href)
                        divLoad.remove()

                     })
                     .catch(error => {
                        console.error("Error:", error)
                        divLoad.remove()
                        displayResultError()
                     })
               },
            },
         ]
      },
      {
         id: 'predicates',
         content: 'Predicates',
         tooltipText: 'choose a predicate',
         selector: 'node',
         submenu: [],
         show: false
      },
      {
         id: 'backlinks',
         content: 'Backlinks',
         tooltipText: 'choose a backlink',
         selector: 'node',
         hasTrailingDivider: true,
         submenu: [],
         show: false
      },
      {
         id: 'mergeNodes',
         content: 'Merge nodes',
         tooltipText: 'Merges selected nodes if they have the same type',
         selector: 'node:selected',
         onClickFunction: (event) => {
            const nodesToMerge = {}
            cy.elements('node:selected').forEach(node => {
               const typeUri = node.data('type')
               if (!(typeUri in nodesToMerge)) {
                  nodesToMerge[typeUri] = []
               }

               nodesToMerge[typeUri].push(node)
            })

            Object.keys(nodesToMerge).forEach(typeUri => {
               const nodes = nodesToMerge[typeUri]
               if (nodes.length == 1) {
                  return
               }

               const mergeNodeId = generateId("node")
               const mergeNodeData = {
                  id: mergeNodeId,
                  label: nodes[0].data('label'),
                  ...getDefaultColors(),
                  type: nodes[0].data('type'),
                  filter: [] // TODO merge filter rules? or leave them empty
               }

               cy.add({
                  group: 'nodes',
                  data: mergeNodeData,
                  position: nodes[0].position()
               })

               nodes.forEach(node => {
                  cy.elements(`edge[source='${node.data('id')}']`).forEach((edge) => {
                     edge.move({ 'source': mergeNodeId })
                  })

                  cy.elements(`edge[target='${node.data('id')}']`).forEach((edge) => {
                     edge.move({ 'target': mergeNodeId })
                  })

                  node.remove()
               })
            })

            // clean up duplicate edge with same source, target and type
            let edgesByKey = {}
            cy.elements('edge').forEach((edge) => {
               const key = `${edge.data('source')}${edge.data("target")}${edge.data('type')}`
               if (!(key in edgesByKey)) {
                  edgesByKey[key] = []
               }
               edgesByKey[key].push(edge)
            })

            Object.values(edgesByKey).forEach((duplicateEdges) => {
               duplicateEdges.splice(1).forEach((item) => {
                  item.remove()
               })
            })
         }
      }
   ]
})

cy.on("cxttap", "node", (event) => {

   if (event.target.data('type')) {
      contextMenu.hideMenuItem("types")
      const type = event.target.data("type")

      // add predicates
      const predicate_menu = {
         id: 'predicates',
         content: 'Predicates',
         tooltipText: 'choose a predicate',
         selector: 'node',
         hasTrailingDivider: true,
         submenu: []
      }

      contextMenu.removeMenuItem("predicates")
      contextMenu.appendMenuItem(predicate_menu)

      if (type in predicates_by_type) {
         for (const predicate of predicates_by_type[type]) {
            if (predicate.range_label) {
               updatePredicatesAndBacklinks(predicate.range)
               const item = {
                  id: `${event.target.id()}:pred:${predicate.pred}`,
                  content: `${predicate.label} (${predicate.range_label})`,
                  onClickFunction: (event) => {
                     addConnectedNode(event.target, predicate, false)
                  }
               }
               contextMenu.appendMenuItem(item, "predicates")
            }
         }
      }

      // add backlinks
      const backlink_menu = {
         id: 'backlinks',
         content: 'Backlinks',
         tooltipText: 'choose a backlink',
         selector: 'node',
         hasTrailingDivider: true,
         submenu: []
      }

      contextMenu.removeMenuItem("backlinks")
      contextMenu.appendMenuItem(backlink_menu)

      if (type in backlinks_by_type) {
         for (const backlink of backlinks_by_type[type]) {
            if (backlink.domain_label) {
               updatePredicatesAndBacklinks(backlink.domain)
               const item = {
                  id: `${event.target.id()}:backlink:${backlink.pred}`,
                  content: `${backlink.label} (${backlink.domain_label})`,
                  onClickFunction: (event) => {
                     addConnectedNode(event.target, backlink, true)
                  }
               }
               contextMenu.appendMenuItem(item, "backlinks")
            }
         }
      }
   } else {
      contextMenu.showMenuItem("types")
      contextMenu.hideMenuItem("predicates")
      contextMenu.hideMenuItem("backlinks")
   }
})

cy.on("cxttap", "edge", (event) => {
   const pred = event.target.data('type')
   const source = event.target.source()
   const target = event.target.target()
   let validPredicates = predicates_by_type[source.data('type')].filter(predicate => predicate.range == target.data('type'))
   const usedPredicates = source.edgesWith(target).map(edge => edge.data('type'))
   validPredicates = validPredicates.filter(pred => !usedPredicates.includes(pred.pred))

   if (validPredicates.length == 0) {
      contextMenu.disableMenuItem("addEdge")
   } else {
      contextMenu.removeMenuItem("addEdge")

      const addEdge = {
         id: 'addEdge',
         content: 'add edge',
         tooltipText: 'adds an edge between the same two nodes',
         selector: 'edge',
         submenu: validPredicates.map(pred => {
            return {
               id: `${source.data('type')}:edge:${pred.pred}`,
               content: `${pred.label}`,
               onClickFunction: event => {
                  cy.add({
                     group: 'edges',
                     data: {
                        id: generateId("edge"),
                        source: source.id(),
                        target: target.id(),
                        label: pred.label,
                        type: pred.pred
                     }
                  })
               }
            }
         }),
         hasTrailingDivider: true
      }
      contextMenu.appendMenuItem(addEdge)
   }
})

function getGraphFor(node, result) {
   if (node.id() in result) {
      return;
   }

   result[node.id()] = {
      type: node.data('type'),
      predicates: [],
      filter: node.data('filter')
   }

   if ("gephinode" in node.data()) {
      result[node.id()]["gephinode"] = true
   }

   if ("gephiedge" in node.data()) {
      result[node.id()]["gephiedge"] = true
   }

   for (const edge of node.connectedEdges()) {
      if (node.id() == edge.source().id()) {
         result[node.id()].predicates.push({ id: edge.id(), type: edge.data('type'), target: edge.target().id(), label: edge.data('label') })
      }
      getGraphFor(edge.target(), result)
      getGraphFor(edge.source(), result)
   }
}

function createEmptyNodeData(nodeID, label, typeUri) {
   return {
      id: nodeID,
      label: label,
      name: "",
      ...getDefaultColors(),
      type: typeUri,
      filter: []
   }
}

function createNode(position) {
   const nodeData = createEmptyNodeData(generateId("node"), "choose a Type", null)

   cy.add({
      group: 'nodes',
      data: nodeData,
      position: position
   })
}


document.addEventListener("DOMContentLoaded", function () {
   const storedData = JSON.parse(localStorage.getItem("sparqlBuilderGraph"))
   cy.json(storedData)
   cy.elements('node').map(node => {
      node.style('width', (node) => {
         const canvas = new OffscreenCanvas(0, 0)
         const context = canvas.getContext('2d')
         const metrics = context.measureText(node.data('label'))
         return metrics.width
      })
   })
   loadTypes()

   
})

function loadTypes() {
   fetch('/applications/types')
      .then(parseJsonResponse)
      .then(data => {
         contextMenu.removeMenuItem("types")
         const item = {
            id: 'types',
            content: 'Choose type',
            tooltipText: 'This node represents a type like Character or Work. Choose a type to see available predicates, backlinks and filter options.',
            selector: 'node',
            hasTrailingDivider: true,
            submenu: []
         }
         contextMenu.appendMenuItem(item)

         data.types.forEach(type => {
            updatePredicatesAndBacklinks(type.type)
            const subItem = {
               id: type.type,
               content: `${type.label} (${type.graphLabel})`,
               onClickFunction: function (event) {
                  updateType(event.target, type)
                  
               },
            }
            contextMenu.appendMenuItem(subItem, item.id)
         })
      })
      .catch(error => {
         console.error("Error fetching types:", error)
      })
}

function updatePredicatesAndBacklinks(type_uri) {
   if (!(type_uri in predicates_by_type)) {
      fetch(applicationUrl("/applications/predicates_for_type", {uri: type_uri}))
         .then(parseJsonResponse)
         .then(data => {
            predicates_by_type[type_uri] = data.predicates
         })
         .catch(error => {
            console.error("Error fetching predicates:", error)
         })
   }

   if (!(type_uri in backlinks_by_type)) {
      fetch(applicationUrl("/applications/backlinks_for_type", {uri: type_uri}))
         .then(parseJsonResponse)
         .then(data => {
            backlinks_by_type[type_uri] = data.predicates
         })
         .catch(error => {
            console.error("Error fetching backlinks:", error)
         })
   }
}

function createNumberFilter(div, filterEntry) {
   filterEntry.objectType = "number"
   if (filterEntry.filterValues) {
      div.classList.add("number")
      const minInput = document.createElement("input");
      minInput.type = "number"
      div.appendChild(minInput)
      if (filterEntry.filterValues.minValue) minInput.min = filterEntry.filterValues.minValue
      if (filterEntry.filterValues.maxValue) minInput.max = filterEntry.filterValues.maxValue
      if (filterEntry.filterValues.minValue) minInput.placeholder = filterEntry.filterValues.minValue
      if (filterEntry.filterValues.userMinValue) minInput.value = filterEntry.filterValues.userMinValue
      minInput.name = "min"


      minInput.addEventListener("input", () => {
         filterEntry.filterValues.userMinValue = Number(minInput.value)
         
      })

      const maxInput = document.createElement("input");
      maxInput.type = "number"
      div.appendChild(maxInput)
      if (filterEntry.filterValues.minValue) maxInput.min = filterEntry.filterValues.minValue
      if (filterEntry.filterValues.maxValue) maxInput.max = filterEntry.filterValues.maxValue
      if (filterEntry.filterValues.maxValue) maxInput.placeholder = filterEntry.filterValues.maxValue
      if (filterEntry.filterValues.userMaxValue) maxInput.value = filterEntry.filterValues.userMaxValue
      maxInput.name = "max"

      maxInput.addEventListener("input", () => {
         filterEntry.filterValues.userMaxValue = Number(maxInput.value)
         
      })


   } else {
   fetch(applicationUrl("/applications/min_max_for_predicate", {pred: filterEntry.predicate.pred, domain: filterEntry.subjectType}))
         .then(parseJsonResponse)
         .then(data => {
            filterEntry.filterValues = {}
            filterEntry.filterValues.minValue = data.value.min
            filterEntry.filterValues.maxValue = data.value.max
            div.classList.add("number")

            const minInput = document.createElement("input");
            minInput.type = "number"
            div.appendChild(minInput)
            minInput.min = filterEntry.filterValues.minValue
            minInput.max = filterEntry.filterValues.maxValue
            minInput.placeholder = filterEntry.filterValues.minValue
            minInput.name = "min"


            minInput.addEventListener("input", () => {
               filterEntry.filterValues.userMinValue = Number(minInput.value)
               
            })

            const maxInput = document.createElement("input");
            maxInput.type = "number"
            div.appendChild(maxInput)
            maxInput.min = filterEntry.filterValues.minValue
            maxInput.max = filterEntry.filterValues.maxValue
            maxInput.placeholder = filterEntry.filterValues.maxValue
            maxInput.name = "max"

            maxInput.addEventListener("input", () => {
               filterEntry.filterValues.userMaxValue = Number(maxInput.value)
               
            })
         })
         .catch(error => {
            console.error("Error fetching min max:", error)
         })
   }
}


function createStringFilter(div, filterEntry) {
   filterEntry.objectType = "string"
   div.classList.add("string")
   if (!filterEntry.filterValues) filterEntry.filterValues = []

   const divLoad = document.createElement("div")
   divLoad.classList.add("load")
   div.appendChild(divLoad)

   let pred = filterEntry.predicate.pred
   pred = pred.replace("#", "%23")
   fetch(applicationUrl("/applications/literals_for_predicate", {pred, domain: filterEntry.subjectType}))
      .then(parseJsonResponse)
      .then(data => {
         const select = document.createElement("select")
         select.multiple = true
         div.appendChild(select)

         data.entities.map((item) => {
            item["value"] = item["obj"]
            if (filterEntry.filterValues.includes(item["obj"])) {
               item.selected = true
            }
         })

         const multi = new Choices(select, {
            choices: data.entities,
            placeholderValue: "choose an options",
            searchResultLimit: -1,
            duplicateItemsAllowed: false,
            removeItemButton: true,
            searchFields: ["value"]
         })

         select.addEventListener('change', () => {
            filterEntry.filterValues = []
            for (const item of multi.getValue()) {
               filterEntry.filterValues.push(item.value)
               
            }
         })

         divLoad.remove()
      })
      .catch(error => {
         console.error('Error fetching options:', error)
         divLoad.remove()
         const message = document.createElement("p")
         message.textContent = "Failed loading options."
         div.appendChild(message)
      })
}

function createBoolFilter(div, filterEntry) {
   if (!filterEntry.filterValues) {
      filterEntry.filterValues = {}
      filterEntry.filterValues.value = false
   }

   filterEntry.objectType = "bool"
   div.classList.add("bool")

   if (filterEntry.filterValues.value === true) {
      div.innerHTML = `<label>Value: <input type="checkbox" checked/></label>`
   } else {
      div.innerHTML = `<label>Value: <input type="checkbox"/></label>`
   }

   div.addEventListener('change', event => {
      filterEntry.filterValues = {}
      filterEntry.filterValues.value = event.target.checked
      
   })
}

function createCombinationSelection(ul, last_li, type, filterEntry) {
   const new_li = document.createElement("li")
   new_li.classList.add("filter")
   ul.insertBefore(new_li, last_li)
   const select = document.createElement("select")
   new_li.appendChild(select)
   select.innerHTML = `
    <option value="null">select an option</option>
    <option value="OR" ${filterEntry.filterType === "OR" ? "selected" : ""}>OR</option>
    <option value="predicate" ${filterEntry.filterType === "predicate" ? "selected" : ""}>predicate</option>
    <option value="remove">❌</option>
    `

   if (filterEntry.filterType === "predicate") {
      getPredicates(new_li, type, filterEntry)
   }

   if (filterEntry.filterType === "OR") {
      createSubList(new_li, type, filterEntry.filter)
   }

   select.addEventListener('change', (event) => {
      const selected = select.options[select.selectedIndex]
      if (selected.value == "OR") {
         let li = select.closest("li")
         for (const child of Array.from(li.children)) {
            if (child != select) {
               child.remove()
            }
         }
         filterEntry.filterType = "OR"
         filterEntry.filter = []
         createSubList(li, type, filterEntry.filter)
      } else if (selected.value == "predicate") {
         filterEntry.filterType = "predicate"
         let li = select.closest("li")
         for (const child of Array.from(li.children)) {
            if (child != select) {
               child.remove()
            }
         }
         getPredicates(li, type, filterEntry)
      } else if (selected.value == "remove") {
         let li = event.target.closest("li")
         li.remove()
         filterEntry.filterType = "remove"
      }
   })
}

function createFreeTextStringFilter(div, filterEntry){
   filterEntry.objectType = "freeText"
   div.classList.add("string")

   const textInput = document.createElement("input")
   textInput.type = "text"
   div.appendChild(textInput)

   if (filterEntry.filterValues){
      textInput.value = filterEntry.filterValues
   }

   textInput.addEventListener("input", (event) =>{
      filterEntry.filterValues = event.target.value
   })
}

function createStringFilterType(div, filterEntry){
   const stringFilterTypeSelect = document.createElement("select")
   
   div.appendChild(stringFilterTypeSelect)

   if (filterEntry.objectType === "string"){
      stringFilterTypeSelect.innerHTML = "<option value='freetext'>Free text</option><option value='selection' selected>Choose from selection</option>"
      createStringFilter(div, filterEntry)
   } else {
      stringFilterTypeSelect.innerHTML = "<option value='freetext' selected>Free text</option><option value='selection'>Choose from selection</option>"
      createFreeTextStringFilter(div, filterEntry)
   }

   stringFilterTypeSelect.addEventListener("change", (event) => {
      console.log(div)

      const choices = div.querySelector("div.choices")
      if (choices) {choices.remove()}
      const textInput = div.querySelector('input[type="text"]')
      if (textInput) {textInput.remove()}
      filterEntry.filterValues = null

      if (event.target.value == "freetext"){
         createFreeTextStringFilter(div, filterEntry)
      } else if (event.target.value == "selection"){
         createStringFilter(div, filterEntry)
      }
   })
}

function createFilter(div, filterEntry) {
   if (filterEntry.predicate.range) {
      switch (filterEntry.predicate.range) {
         case "http://www.w3.org/2000/01/rdf-schema#Literal":
            createStringFilterType(div, filterEntry)
            break
         case "http://www.w3.org/2001/XMLSchema#integer":
            createNumberFilter(div, filterEntry)
            break
         case "http://www.w3.org/2001/XMLSchema#float":
            createNumberFilter(div, filterEntry)
            break
         case "http://www.w3.org/2001/XMLSchema#boolean":
            createBoolFilter(div, filterEntry)
            break
      }
   } else {
      console.error("cannot create Filter without range or domain")
   }
}

function getPredicates(li, type, filterEntry) {
   let data = structuredClone(predicates_by_type[type])

   const predicateSelect = document.createElement("select")
   li.appendChild(predicateSelect)
   let filtered = data.filter(item => {
      return ["http://www.w3.org/2000/01/rdf-schema#Literal",
         "http://www.w3.org/2001/XMLSchema#integer",
         "http://www.w3.org/2001/XMLSchema#float",
         "http://www.w3.org/2001/XMLSchema#boolean"].includes(item.range)
   })

   filtered.forEach(item => {
      item["value"] = item["pred"]
      if (filterEntry.predicate && item.pred == filterEntry.predicate.pred) {
         item.selected = true
      }
   })

   let predicates = {}
   filtered.forEach(item => predicates[item["value"]] = item)
   const choice = new Choices(predicateSelect, {
      choices: filtered,
      placeholderValue: "choose a predicate",
      searchResultLimit: -1,
      searchFields: ["label"],
   })

   const div = document.createElement("div")
   div.classList.add("filter")
   li.appendChild(div)

   const a = document.createElement("a")
   a.href = "#"
   li.appendChild(a)

   a.addEventListener("click", (event) => {
      event.preventDefault()
      event.stopPropagation()

      if (a.textContent == "add Filter") {
         createFilter(div, filterEntry)
         a.textContent = "remove Filter"
      } else {
         div.innerHTML = ""
         div.className = "filter"
         a.textContent = "add Filter"
         delete filterEntry.filterValues
      }
      
   })

   if (filterEntry.filterValues) {
      a.textContent = "remove Filter"
      createFilter(div, filterEntry)
   } else {
      a.textContent = "add Filter"
   }

   predicateSelect.addEventListener('change', () => {
      delete filterEntry.filterValues
      div.innerHTML = ""
      div.className = "filter"
      a.textContent = "add Filter"

      for (const entry of li.querySelectorAll(":scope > div.entries")) {
         entry.remove()
      }

      let option = choice.getValue()
      const predicate = predicates[option.value]
      filterEntry.predicate = predicate
      
   })
}


function createSubList(parent, type, filterEntries) {
   const div = document.createElement("div")
   div.classList.add("entries")
   parent.appendChild(div)

   const ul = document.createElement("ul")
   div.appendChild(ul)

   const li = document.createElement("li")
   ul.appendChild(li)
   const a = document.createElement("a")
   a.href = "#"
   a.textContent = "add"
   li.appendChild(a)

   for (let i = filterEntries.length - 1; i >= 0; i--) {
      if (filterEntries[i].filterType == "remove") {
         filterEntries.splice(i, 1);
      }
   }

   for (const filterEntry of filterEntries) {
      createCombinationSelection(ul, li, type, filterEntry)
   }

   ul.addEventListener('click', (event) => {
      if (event.target.tagName.toLowerCase() == "a") {
         event.preventDefault()
         event.stopPropagation()
         const newEntry = {
            subjectType: type
         }
         filterEntries.push(newEntry)
         createCombinationSelection(ul, li, type, newEntry)
      }
   })
}

// const filterRoot = document.getElementById("filter")
// filterRoot.addEventListener("click", event => {
//    if (event.target.tagName.toLowerCase() == "a") {
//       event.preventDefault()
//       event.stopPropagation()
//       const selectedNode = cy.elements('node:selected')[0]
//       if (selectedNode && selectedNode.data('type')) {
//          createSubList(filterRoot, selectedNode.data('type'))
//       }
//    }
// })

function displayQuery(query){
   const resultDiv = document.getElementById("results")
   const pre = document.createElement("pre")
   const code = document.createElement("code")
   code.className = "sparql"
   code.textContent = String(query)
   pre.appendChild(code)
   resultDiv.replaceChildren(pre)
}

function createTable(resultJson) {
   const resultDiv = document.getElementById("results")
   resultDiv.replaceChildren()
   const heading = document.createElement("h2")
   heading.textContent = `Results: ${resultJson.results.bindings.length}`
   resultDiv.appendChild(heading)
   const table = document.createElement("table")
   resultDiv.appendChild(table)

   const headerRow = document.createElement("tr")
   const header = ["row"].concat(resultJson.head.vars)
   header.forEach(headerText => {
      const th = document.createElement("th")
      th.textContent = headerText
      headerRow.appendChild(th)
   })
   table.appendChild(headerRow)
   let curRow = 1

   resultJson.results.bindings.forEach(rowData => {
      const row = document.createElement("tr")

      const td = document.createElement("td")
      td.textContent = curRow
      row.appendChild(td)
      curRow++

      resultJson.head.vars.forEach(key => {
         const td = document.createElement("td")
         row.appendChild(td)
         if (key in rowData) {
            if (rowData[key].type == "uri") {
               appendUriLink(td, rowData[key].value)
            } else if (rowData[key].type == "literal") {
               td.textContent = rowData[key].value
            }
         }
      })

      table.appendChild(row)
   })
}

function createContextTable(resultJson) {
   const resultDiv = document.getElementById("results")
   resultDiv.replaceChildren()
   const table = document.createElement("table")
   for (const [label, key] of [
      ["Count all entities", "all_entities"],
      ["Count entities with used predicates", "entities_with_predicates"],
      ["Count entities with applied filter", "entities_with_applied_filters"],
   ]) {
      const row = document.createElement("tr")
      const labelCell = document.createElement("td")
      const valueCell = document.createElement("td")
      labelCell.textContent = label
      valueCell.textContent = String(resultJson[key] ?? "")
      row.append(labelCell, valueCell)
      table.appendChild(row)
   }
   resultDiv.appendChild(table)
}

let abortController;
let timeoutID;
function updateQueryList() {
   if (abortController && timeoutID) {
      clearTimeout(timeoutID)
      abortController.abort()
   }
   abortController = new AbortController()
   const queryDiv = document.getElementById("queries")
   queryDiv.innerHTML = ""
   const ul = document.createElement("ul")
   queryDiv.appendChild(ul)

   const queries = []

   for (const node of cy.elements("node")) {
      if (queries.length == 0) {
         const newQuery = cy.elements().bfs({ root: node })
         queries.push(newQuery)
      }

      let nodeInQuery = false
      for (const query of queries) {
         if (query.path.contains(node)) {
            nodeInQuery = true
         }
      }

      if (!nodeInQuery) {
         const newQuery = cy.elements().bfs({ root: node })
         queries.push(newQuery)
      }
   }

   for (const [index, query] of queries.entries()) {
      const queryLi = document.createElement("li")
      ul.appendChild(queryLi)
      const queryLink = document.createElement("a")
      queryLink.href = "#"
      queryLink.textContent = `query-${index + 1}`

      queryLink.addEventListener('mouseover', (event) => {
         query.path.nodes().addClass("hovered")
      })

      queryLink.addEventListener('mouseout', (event) => {
         query.path.nodes().removeClass("hovered")
      })

      queryLink.addEventListener('click', (event) => {
         event.preventDefault()

         cy.nodes().unselect()
         query.path.nodes().select()
         cy.animate(
            {
               fit: {
                  eles: query.path.nodes(),
                  padding: 200
               }
            }, {
            duration: 200
         }, {
            easing: "easeInOutExpo"
         }
         )
      })
      queryLi.appendChild(queryLink)
      const queryUl = document.createElement("ul")
      queryLi.appendChild(queryUl)

      for (const node of query.path.nodes()) {
         const nodeLi = document.createElement("li")
         queryUl.appendChild(nodeLi)
         const nodeLink = document.createElement("a")
         nodeLink.href = "#"
         if (node.data("name")) {
            nodeLink.textContent = `${node.data("name")}`
         } else {
            nodeLink.textContent = `${node.data("label")}`
         }
         nodeLi.appendChild(nodeLink)


         const query = {}
         query.queryType = "context"
         const nodes = {}
         getGraphFor(node, nodes)
         query.nodes = nodes

         query.main = node.data("id")
         const signal = abortController.signal

         timeoutID = setTimeout(() => {
            fetch("/applications/sparql_builder_graph", {
               signal,
               method: "POST",
               headers: {
                  "Content-Type": "application/json"
               },
               body: JSON.stringify(query)
            })
               .then(parseJsonResponse)
               .then(result => {
                  if (node.data("name")) {
                     nodeLink.textContent = `${node.data("name")}`
                     const ul = document.createElement("ul")
                     nodeLi.appendChild(ul)
                     appendContextSummary(ul, result)
                  } else {
                     nodeLink.textContent = `${node.data("label")}`
                     const ul = document.createElement("ul")
                     nodeLi.appendChild(ul)
                     appendContextSummary(ul, result)
                  }
               })
               .catch(error => {
                  if (error.name === "AbortError" || error.name === "NetworkError") { }
                  else {
                     console.error("Error:", error)
                  }
               })
         }, 10000)


         nodeLi.appendChild(nodeLink)

         nodeLink.addEventListener('mouseover', (event) => {
            node.addClass("hovered")
         })

         nodeLink.addEventListener('mouseout', (event) => {
            node.removeClass("hovered")
         })

         nodeLink.addEventListener('click', (event) => {
            event.preventDefault()

            cy.nodes().unselect()
            node.select()
            updateTable(node)
            cy.animate(
               {
                  fit: {
                     eles: node,
                     padding: 200
                  }
               }, {
               duration: 200
            }, {
               easing: "easeInOutExpo"
            })
         })
      }
   }
}

window.addEventListener("beforeunload", () => {
   const json = cy.json()
   delete json.style
   localStorage.setItem("sparqlBuilderGraph", JSON.stringify(json))
})
