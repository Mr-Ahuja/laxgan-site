/**
 * LeftRailContext — lets any page override the left sidebar rail.
 *
 * Usage in a page:
 *   const { setRailContent } = useLeftRail();
 *   useEffect(() => {
 *     setRailContent(<MyPanel />);
 *     return () => setRailContent(null);   // restore default on unmount
 *   }, [deps, setRailContent]);
 *
 * AppLayout reads `railContent` and renders it instead of <Watchlist />
 * when non-null (and rail=true).
 */

import {
  createContext,
  useCallback,
  useContext,
  useState,
  type ReactNode,
} from "react";

interface LeftRailContextValue {
  railContent: ReactNode;
  setRailContent: (node: ReactNode) => void;
}

const LeftRailContext = createContext<LeftRailContextValue>({
  railContent: null,
  setRailContent: () => {},
});

export function LeftRailProvider({ children }: { children: ReactNode }) {
  const [railContent, setRailContentState] = useState<ReactNode>(null);

  // Stable reference so pages can safely include it in useEffect deps
  const setRailContent = useCallback((node: ReactNode) => {
    setRailContentState(node);
  }, []);

  return (
    <LeftRailContext.Provider value={{ railContent, setRailContent }}>
      {children}
    </LeftRailContext.Provider>
  );
}

export function useLeftRail() {
  return useContext(LeftRailContext);
}
