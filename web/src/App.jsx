import { BrowserRouter, Routes, Route, NavLink } from 'react-router-dom'
import Realtime from './pages/Realtime.jsx'
import History from './pages/History.jsx'

export default function App() {
  return (
    <BrowserRouter>
      <nav>
        <span className="brand">n8monitor</span>
        <NavLink to="/" end>Realtime</NavLink>
        <NavLink to="/history">History</NavLink>
      </nav>
      <Routes>
        <Route path="/" element={<Realtime />} />
        <Route path="/history" element={<History />} />
      </Routes>
    </BrowserRouter>
  )
}
