import { render } from 'preact';
import '@fontsource-variable/inter';
import '@fontsource-variable/jetbrains-mono';
import './lib/stylePx';
import './index.css';
import { App } from './App';

render(<App />, document.getElementById('app'));
