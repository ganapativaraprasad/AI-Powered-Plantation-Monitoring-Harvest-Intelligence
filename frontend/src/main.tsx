import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { App } from './App'
import { ConfirmationProvider } from './popups'
import './styles.css'
createRoot(document.getElementById('root')!).render(<BrowserRouter><ConfirmationProvider><App/></ConfirmationProvider></BrowserRouter>)
