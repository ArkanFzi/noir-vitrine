// vitrine-oci-exporter — read-only telemetry companion for Room 3
// (Engineering & Agentic Command Lab).
//
// Pure Go (CGO_ENABLED=0). Listens only on the tailnet address (default
// 100.64.0.2:8790), authenticates with a bearer token file (0600), and caches
// the JSON snapshot for ~3 seconds so repeated Room 3 refreshes never hammer
// SQLite or Docker.
package main

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"flag"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

type snapshotServer struct {
	mu     sync.RWMutex
	body   []byte
	at     time.Time
	ttl    time.Duration
	collect func(context.Context) Snapshot
}

func newSnapshotServer(collect func(context.Context) Snapshot, ttl time.Duration) *snapshotServer {
	return &snapshotServer{collect: collect, ttl: ttl}
}

func (s *snapshotServer) snapshot(ctx context.Context) ([]byte, error) {
	s.mu.RLock()
	if s.body != nil && time.Since(s.at) < s.ttl {
		b := s.body
		s.mu.RUnlock()
		return b, nil
	}
	s.mu.RUnlock()

	s.mu.Lock()
	defer s.mu.Unlock()
	if s.body != nil && time.Since(s.at) < s.ttl {
		return s.body, nil
	}
	cctx, cancel := context.WithTimeout(ctx, 2500*time.Millisecond)
	defer cancel()
	snap := s.collect(cctx)
	snap.TS = time.Now().UnixMilli()
	raw, err := json.Marshal(snap)
	if err != nil {
		return nil, err
	}
	s.body = raw
	s.at = time.Now()
	return raw, nil
}

func readToken(path string) (string, error) {
	st, err := os.Stat(path)
	if err != nil {
		return "", err
	}
	if st.Mode().Perm()&0o077 != 0 {
		return "", errors.New("token file must be 0600 (mode " + st.Mode().Perm().String() + ")")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	tok := strings.TrimSpace(string(raw))
	if tok == "" {
		return "", errors.New("token file is empty")
	}
	return tok, nil
}

func withAuth(tok string, next http.Handler) http.Handler {
	want := []byte("Bearer " + tok)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		got := []byte(r.Header.Get("Authorization"))
		if len(got) != len(want) || subtle.ConstantTimeCompare(got, want) != 1 {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusUnauthorized)
			_, _ = w.Write([]byte(`{"error":"unauthorized"}`))
			return
		}
		next.ServeHTTP(w, r)
	})
}

func main() {
	home, _ := os.UserHomeDir()
	addr := flag.String("addr", envOr("VITRINE_EXPORTER_ADDR", "100.64.0.2:8790"), "listen address (tailnet only)")
	tokenPath := flag.String("token-file", envOr("VITRINE_EXPORTER_TOKEN_FILE", filepath.Join(home, ".config/vitrine-oci-exporter/token")), "bearer token file (0600)")
	cacheMS := flag.Int("cache-ms", 3000, "snapshot cache lifetime in milliseconds")
	flag.Parse()

	tok, err := readToken(*tokenPath)
	if err != nil {
		log.Fatalf("token tidak valid: %v", err)
	}

	collector := newCollector(home)
	srv := newSnapshotServer(collector.collect, time.Duration(*cacheMS)*time.Millisecond)

	mux := http.NewServeMux()
	mux.HandleFunc("/snapshot", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet {
			w.WriteHeader(http.StatusMethodNotAllowed)
			return
		}
		raw, err := srv.snapshot(r.Context())
		if err != nil {
			http.Error(w, `{"error":"collect failed"}`, http.StatusInternalServerError)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		_, _ = w.Write(raw)
	})
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"status":"ok"}`))
	})

	httpSrv := &http.Server{
		Addr:              *addr,
		Handler:           withAuth(tok, mux),
		ReadHeaderTimeout: 3 * time.Second,
		ReadTimeout:       5 * time.Second,
		WriteTimeout:      10 * time.Second,
		IdleTimeout:       30 * time.Second,
	}
	log.Printf("vitrine-oci-exporter listening on %s", *addr)
	if err := httpSrv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatal(err)
	}
}

func envOr(key, def string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return def
}
