import * as React from 'react'
import { createRoot } from 'react-dom/client'
import { createWikiView } from '../../client/view.mjs'
import { createReader } from './transport.mjs'

const WikiView = createWikiView(React, createReader(), undefined, { browseOnly: true })
createRoot(document.getElementById('root')).render(React.createElement(WikiView))
