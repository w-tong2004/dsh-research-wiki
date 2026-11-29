import * as React from 'react'
import { createRoot } from 'react-dom/client'
import { createWikiView } from '../../client/view.mjs'
import { createReader } from './transport.mjs'

const { read, collaboration } = createReader()
const WikiView = createWikiView(React, read, undefined, { browseOnly: true, stylesInHead: true, collaboration })
createRoot(document.getElementById('root')).render(React.createElement(WikiView))
