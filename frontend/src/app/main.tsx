import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import {WorkspacePreferencesProvider} from '../components/WorkspacePreferences';
import '../styles/app.css';
import '../styles/photos.css';
import '../styles/studio.css';
import '../styles/color-motion.css';
createRoot(document.getElementById('root')!).render(<StrictMode><WorkspacePreferencesProvider><App/></WorkspacePreferencesProvider></StrictMode>);
