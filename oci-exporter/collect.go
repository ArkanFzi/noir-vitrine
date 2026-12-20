package main

import (
	"bufio"
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	_ "modernc.org/sqlite"
)

// ---- Snapshot schema (shared with Rust rooms/lab/state.rs) -----------------

type Snapshot struct {
	TS         int64      `json:"ts"`
	Host       string     `json:"host"`
	System     SystemInfo `json:"system"`
	Docker     []DockerApp `json:"docker"`
	Gateway    Gateway    `json:"gateway"`
	Kanban     Kanban     `json:"kanban"`
	Traces     []Trace    `json:"traces"`
	Sparkline  Sparkline  `json:"sparkline"`
	Automation Automation `json:"automation"`
}

type SystemInfo struct {
	Hostname string  `json:"hostname"`
	CPUModel string  `json:"cpu_model"`
	CPUs     int     `json:"cpus"`
	Load1    float64 `json:"load1"`
	Load5    float64 `json:"load5"`
	Load15   float64 `json:"load15"`
	RAMTotal uint64  `json:"ram_total"`
	RAMUsed  uint64  `json:"ram_used"`
	DiskTotal uint64 `json:"disk_total"`
	DiskUsed uint64  `json:"disk_used"`
	UptimeSec float64 `json:"uptime_sec"`
}

type DockerApp struct {
	Name       string   `json:"name"`
	State      string   `json:"state"`
	Healthy    bool     `json:"healthy"`
	Containers int      `json:"containers"`
	Running    int      `json:"running"`
	Ports      []string `json:"ports"`
	Image      string   `json:"image"`
	Status     string   `json:"status"`
}

type Gateway struct {
	Active          bool     `json:"active"`
	State           string   `json:"state"`
	Version         string   `json:"version"`
	DefaultModel    string   `json:"default_model"`
	WorkerModel     string   `json:"worker_model"`
	ActiveChildren  int      `json:"active_children"`
	Profiles        []string `json:"profiles"`
	MCPCount        int      `json:"mcp_count"`
	MCPOK           bool     `json:"mcp_ok"`
	PlatformsOK     int      `json:"platforms_ok"`
	PlatformsTotal  int      `json:"platforms_total"`
}

type Kanban struct {
	Active int         `json:"active"`
	Todo   int         `json:"todo"`
	Doing  int         `json:"doing"`
	Done   int         `json:"done"`
	Tasks  []KanbanTask `json:"tasks"`
}

type KanbanTask struct {
	ID       string `json:"id"`
	Title    string `json:"title"`
	Status   string `json:"status"`
	Priority int    `json:"priority"`
	Assignee string `json:"assignee"`
}

type Trace struct {
	Name      string `json:"name"`
	TraceName string `json:"trace_name"`
	Model     string `json:"model"`
	LatencyMS int64  `json:"latency_ms"`
	Status    string `json:"status"`
	Tokens    int64  `json:"tokens"`
	Start     string `json:"start"`
	Type      string `json:"type"`
}

type Sparkline struct {
	LatencyMS []int64 `json:"latency_ms"`
	Tokens    []int64 `json:"tokens"`
}

type Automation struct {
	WyomingActive bool     `json:"wyoming_active"`
	ClaimActive   bool     `json:"claim_active"`
	ClaimSince    string   `json:"claim_since"`
	ClaimHeartbeat string  `json:"claim_heartbeat"`
	Timers        []Timer  `json:"timers"`
}

type Timer struct {
	Name   string `json:"name"`
	Next   string `json:"next"`
	Last   string `json:"last"`
	Active string `json:"active"`
}

// ---- Collector -------------------------------------------------------------

type collector struct {
	home       string
	dockerHTTP *http.Client
}

func newCollector(home string) *collector {
	tr := &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			d := net.Dialer{Timeout: 600 * time.Millisecond}
			return d.DialContext(ctx, "unix", "/var/run/docker.sock")
		},
		DisableKeepAlives: true,
	}
	return &collector{
		home:       home,
		dockerHTTP: &http.Client{Transport: tr, Timeout: 1200 * time.Millisecond},
	}
}

func (c *collector) collect(ctx context.Context) Snapshot {
	host, _ := os.Hostname()
	snap := Snapshot{Host: host}
	snap.System = collectSystem()
	snap.Docker = c.collectDocker(ctx)
	snap.Gateway = c.collectGateway(ctx)
	snap.Kanban = c.collectKanban(ctx)
	snap.Traces, snap.Sparkline = c.collectTraces(ctx)
	snap.Automation = c.collectAutomation(ctx)
	if snap.Docker == nil {
		snap.Docker = []DockerApp{}
	}
	if snap.Traces == nil {
		snap.Traces = []Trace{}
	}
	if snap.Kanban.Tasks == nil {
		snap.Kanban.Tasks = []KanbanTask{}
	}
	if snap.Gateway.Profiles == nil {
		snap.Gateway.Profiles = []string{}
	}
	if snap.Automation.Timers == nil {
		snap.Automation.Timers = []Timer{}
	}
	if snap.Sparkline.LatencyMS == nil {
		snap.Sparkline.LatencyMS = []int64{}
	}
	if snap.Sparkline.Tokens == nil {
		snap.Sparkline.Tokens = []int64{}
	}
	return snap
}

func collectSystem() SystemInfo {
	info := SystemInfo{}
	info.Hostname, _ = os.Hostname()
	info.CPUs = 1
	if raw, err := os.ReadFile("/proc/cpuinfo"); err == nil {
		for _, line := range strings.Split(string(raw), "\n") {
			if strings.HasPrefix(line, "model name") {
				if _, v, ok := strings.Cut(line, ":"); ok {
					info.CPUModel = strings.TrimSpace(v)
				}
			}
			if strings.HasPrefix(line, "processor") {
				info.CPUs++
			}
		}
		info.CPUs--
		if info.CPUs < 1 {
			info.CPUs = 1
		}
	}
	if raw, err := os.ReadFile("/proc/loadavg"); err == nil {
		f := strings.Fields(string(raw))
		if len(f) >= 3 {
			info.Load1, _ = strconv.ParseFloat(f[0], 64)
			info.Load5, _ = strconv.ParseFloat(f[1], 64)
			info.Load15, _ = strconv.ParseFloat(f[2], 64)
		}
	}
	if raw, err := os.ReadFile("/proc/meminfo"); err == nil {
		var total, avail uint64
		for _, line := range strings.Split(string(raw), "\n") {
			f := strings.Fields(line)
			if len(f) < 2 {
				continue
			}
			v, _ := strconv.ParseUint(f[1], 10, 64)
			switch f[0] {
			case "MemTotal:":
				total = v * 1024
			case "MemAvailable:":
				avail = v * 1024
			}
		}
		info.RAMTotal = total
		if total > avail {
			info.RAMUsed = total - avail
		}
	}
	if raw, err := os.ReadFile("/proc/uptime"); err == nil {
		f := strings.Fields(string(raw))
		if len(f) > 0 {
			info.UptimeSec, _ = strconv.ParseFloat(f[0], 64)
		}
	}
	var st syscall.Statfs_t
	if err := syscall.Statfs("/", &st); err == nil {
		info.DiskTotal = st.Blocks * uint64(st.Bsize)
		info.DiskUsed = (st.Blocks - st.Bfree) * uint64(st.Bsize)
	}
	return info
}

type dockerContainer struct {
	Names  []string `json:"Names"`
	Image  string   `json:"Image"`
	State  string   `json:"State"`
	Status string   `json:"Status"`
	Ports  []struct {
		PrivatePort int    `json:"PrivatePort"`
		PublicPort  int    `json:"PublicPort"`
		Type        string `json:"Type"`
	} `json:"Ports"`
}

func (c *collector) collectDocker(ctx context.Context) []DockerApp {
	groups := []struct {
		name  string
		match func(string) bool
		ports []string
	}{
		{"utbk-2027-tracker", func(n string) bool { return strings.HasPrefix(n, "utbk-2027-tracker") }, []string{"3050"}},
		{"portfolio", func(n string) bool { return strings.HasPrefix(n, "portfolio") }, []string{"3060"}},
		{"pickertime-pb", func(n string) bool { return strings.HasPrefix(n, "pickertime") }, []string{"8090"}},
		{"cloudflared", func(n string) bool { return strings.HasPrefix(n, "cloudflared") }, []string{}},
	}
	out := make([]DockerApp, 0, len(groups))
	for _, g := range groups {
		out = append(out, DockerApp{Name: g.name, State: "missing", Ports: append([]string{}, g.ports...), Image: ""})
	}
	req, _ := http.NewRequestWithContext(ctx, http.MethodGet, "http://docker/containers/json?all=1", nil)
	resp, err := c.dockerHTTP.Do(req)
	if err != nil {
		return out
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
	if err != nil {
		return out
	}
	var list []dockerContainer
	if err := json.Unmarshal(body, &list); err != nil {
		return out
	}
	for i := range out {
		out[i].State = "missing"
		out[i].Healthy = false
		out[i].Running = 0
		out[i].Containers = 0
		out[i].Status = ""
	}
	for _, ct := range list {
		if len(ct.Names) == 0 {
			continue
		}
		rawName := strings.TrimPrefix(ct.Names[0], "/")
		for i := range out {
			// Resolve matcher by group index.
			gi := -1
			for k, g := range groups {
				if g.name == out[i].Name {
					gi = k
					break
				}
			}
			if gi < 0 || !groups[gi].match(rawName) {
				continue
			}
			app := &out[i]
			app.Containers++
			if ct.State == "running" {
				app.Running++
			}
			if app.Image == "" {
				app.Image = ct.Image
			}
			if strings.Contains(ct.Status, "unhealthy") {
				app.Healthy = false
			}
			if app.Status == "" {
				app.Status = ct.Status
			}
			// Known public ports come from the group; add any dynamic ones.
			for _, p := range ct.Ports {
				if p.PublicPort > 0 {
					ps := strconv.Itoa(p.PublicPort)
					found := false
					for _, x := range app.Ports {
						if x == ps {
							found = true
						}
					}
					if !found {
						app.Ports = append(app.Ports, ps)
					}
				}
			}
		}
	}
	for i := range out {
		app := &out[i]
		if app.Containers == 0 {
			app.State = "missing"
			app.Healthy = false
			continue
		}
		if app.Running == app.Containers {
			app.State = "running"
			// No "(unhealthy)" in any status => healthy enough.
			app.Healthy = !strings.Contains(app.Status, "unhealthy")
		} else if app.Running > 0 {
			app.State = "degraded"
			app.Healthy = false
		} else {
			app.State = "stopped"
			app.Healthy = false
		}
	}
	return out
}

func (c *collector) collectGateway(ctx context.Context) Gateway {
	g := Gateway{
		DefaultModel: "gemini-4-hydrogen",
		WorkerModel:  "nemotron-3.5-lightning",
	}
	type gs struct {
		GatewayState   string          `json:"gateway_state"`
		ServedProfiles []string        `json:"served_profiles"`
		ActiveAgents   json.RawMessage `json:"active_agents"`
		UpdatedAt      string          `json:"updated_at"`
		Platforms      map[string]struct {
			State string `json:"state"`
		} `json:"platforms"`
	}
	raw, err := os.ReadFile(filepath.Join(c.home, ".hermes", "gateway_state.json"))
	if err == nil {
		var st gs
		if json.Unmarshal(raw, &st) == nil {
			g.State = st.GatewayState
			g.Active = strings.EqualFold(st.GatewayState, "running")
			g.Profiles = st.ServedProfiles
			// active_agents is an int (0); tolerate numeric string.
			var n int
			if json.Unmarshal(st.ActiveAgents, &n) == nil {
				g.ActiveChildren = n
			} else {
				var s string
				if json.Unmarshal(st.ActiveAgents, &s) == nil {
					n, _ = strconv.Atoi(strings.TrimSpace(s))
					g.ActiveChildren = n
				}
			}
			g.PlatformsTotal = len(st.Platforms)
			for _, p := range st.Platforms {
				if p.State == "connected" || p.State == "ready" {
					g.PlatformsOK++
				}
			}
		}
	}
	// Health endpoint gives the running version.
	hc := &http.Client{Timeout: 500 * time.Millisecond}
	if req, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://127.0.0.1:8642/health", nil); err == nil {
		if resp, err := hc.Do(req); err == nil {
			defer resp.Body.Close()
			var h struct {
				Status  string `json:"status"`
				Version string `json:"version"`
			}
			if json.NewDecoder(io.LimitReader(resp.Body, 4096)).Decode(&h) == nil {
				if h.Version != "" {
					g.Version = h.Version
				}
				if h.Status == "ok" {
					g.Active = true
					if g.State == "" {
						g.State = "running"
					}
				}
			}
		}
	}
	g.MCPCount = countMCPProcesses()
	g.MCPOK = g.MCPCount > 0
	return g
}

func countMCPProcesses() int {
	n := 0
	entries, err := os.ReadDir("/proc")
	if err != nil {
		return 0
	}
	for _, e := range entries {
		if !e.IsDir() {
			continue
		}
		if _, err := strconv.Atoi(e.Name()); err != nil {
			continue
		}
		raw, err := os.ReadFile(filepath.Join("/proc", e.Name(), "cmdline"))
		if err != nil || len(raw) == 0 {
			continue
		}
		cmd := strings.ReplaceAll(string(raw), "\x00", " ")
		if strings.Contains(cmd, "mcp-server") || strings.Contains(cmd, "mcp_server") {
			n++
		}
	}
	return n
}

func openRO(path string) (*sql.DB, error) {
	dsn := "file:" + path + "?mode=ro&_pragma=busy_timeout(1000)"
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	return db, nil
}

func (c *collector) collectKanban(ctx context.Context) Kanban {
	k := Kanban{Tasks: []KanbanTask{}}
	db, err := openRO(filepath.Join(c.home, ".hermes-tower", "kanban.db"))
	if err != nil {
		return k
	}
	defer db.Close()
	qctx, cancel := context.WithTimeout(ctx, 900*time.Millisecond)
	defer cancel()
	rows, err := db.QueryContext(qctx, `select status, count(*) from tasks group by status`)
	if err != nil {
		return k
	}
	for rows.Next() {
		var status string
		var n int
		if rows.Scan(&status, &n) == nil {
			switch strings.ToLower(status) {
			case "todo", "pending", "backlog":
				k.Todo += n
			case "in_progress", "in-progress", "doing", "active":
				k.Doing += n
			case "done", "completed", "cancelled", "canceled":
				k.Done += n
			}
		}
	}
	rows.Close()
	k.Active = k.Todo + k.Doing

	rows, err = db.QueryContext(qctx, `select id, title, status, coalesce(priority,1), coalesce(assignee,'') from tasks where lower(status) in ('in_progress','in-progress','doing','active','todo','pending','backlog') order by case when lower(status) in ('in_progress','in-progress','doing','active') then 0 else 1 end, coalesce(priority,1) desc, coalesce(created_at,0) desc limit 5`)
	if err != nil {
		return k
	}
	defer rows.Close()
	for rows.Next() {
		var t KanbanTask
		var title, status, assignee sql.NullString
		var prio sql.NullInt64
		if rows.Scan(&t.ID, &title, &status, &prio, &assignee) == nil {
			t.Title = title.String
			t.Status = status.String
			t.Priority = int(prio.Int64)
			t.Assignee = assignee.String
			k.Tasks = append(k.Tasks, t)
		}
	}
	return k
}

func parseTS(s string) (time.Time, bool) {
	s = strings.TrimSpace(s)
	if s == "" {
		return time.Time{}, false
	}
	for _, layout := range []string{time.RFC3339Nano, time.RFC3339, "2006-01-02T15:04:05.000Z"} {
		if t, err := time.Parse(layout, s); err == nil {
			return t, true
		}
	}
	return time.Time{}, false
}

func tokenTotal(usage string) int64 {
	var m map[string]float64
	if json.Unmarshal([]byte(usage), &m) != nil {
		return 0
	}
	if v, ok := m["total"]; ok {
		return int64(v)
	}
	return int64(m["input"] + m["output"])
}

func (c *collector) collectTraces(ctx context.Context) ([]Trace, Sparkline) {
	sp := Sparkline{LatencyMS: []int64{}, Tokens: []int64{}}
	traces := []Trace{}
	db, err := openRO(filepath.Join(c.home, ".hermes", "observability", "langfuse-lite.db"))
	if err != nil {
		return traces, sp
	}
	defer db.Close()
	qctx, cancel := context.WithTimeout(ctx, 900*time.Millisecond)
	defer cancel()

	rows, err := db.QueryContext(qctx, `select name, coalesce(trace_name,''), coalesce(model,''), coalesce(start_time,''), coalesce(end_time,''), coalesce(level,''), coalesce(usage_details,'{}'), coalesce(status_message,''), coalesce(type,'') from observations order by start_time desc limit 8`)
	if err == nil {
		defer rows.Close()
		for rows.Next() {
			var name, traceName, model, start, end, level, usage, statusMsg, typ string
			if rows.Scan(&name, &traceName, &model, &start, &end, &level, &usage, &statusMsg, &typ) != nil {
				continue
			}
			lat := int64(0)
			if t0, ok := parseTS(start); ok {
				if t1, ok2 := parseTS(end); ok2 && t1.After(t0) {
					lat = t1.Sub(t0).Milliseconds()
				}
			}
			status := "ok"
			if strings.Contains(statusMsg, "error") || strings.EqualFold(level, "ERROR") {
				status = "error"
			} else if end == "" {
				status = "running"
			}
			traces = append(traces, Trace{
				Name: name, TraceName: traceName, Model: model, LatencyMS: lat,
				Status: status, Tokens: tokenTotal(usage), Start: start, Type: typ,
			})
		}
	}

	// Sparkline: last 12 GENERATION observations, chronological.
	srows, err := db.QueryContext(qctx, `select coalesce(start_time,''), coalesce(end_time,''), coalesce(usage_details,'{}') from observations where type = 'GENERATION' order by start_time desc limit 12`)
	if err == nil {
		defer srows.Close()
		type pt struct {
			lat int64
			tok int64
		}
		pts := []pt{}
		for srows.Next() {
			var start, end, usage string
			if srows.Scan(&start, &end, &usage) != nil {
				continue
			}
			lat := int64(0)
			if t0, ok := parseTS(start); ok {
				if t1, ok2 := parseTS(end); ok2 && t1.After(t0) {
					lat = t1.Sub(t0).Milliseconds()
				}
			}
			pts = append(pts, pt{lat: lat, tok: tokenTotal(usage)})
		}
		for i := len(pts) - 1; i >= 0; i-- {
			sp.LatencyMS = append(sp.LatencyMS, pts[i].lat)
			sp.Tokens = append(sp.Tokens, pts[i].tok)
		}
	}
	return traces, sp
}

func runShort(ctx context.Context, name string, args ...string) string {
	cctx, cancel := context.WithTimeout(ctx, 1500*time.Millisecond)
	defer cancel()
	out, err := exec.CommandContext(cctx, name, args...).Output()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(out))
}

func (c *collector) collectAutomation(ctx context.Context) Automation {
	a := Automation{}
	a.WyomingActive = runShort(ctx, "systemctl", "--user", "is-active", "wyoming-hermes-coordinator.service") == "active"
	a.ClaimActive = runShort(ctx, "systemctl", "--user", "is-active", "oci-a1-claim.service") == "active"

	claimShow := runShort(ctx, "systemctl", "--user", "show", "oci-a1-claim.service",
		"-p", "ActiveEnterTimestamp", "-p", "ExecMainStartTimestamp", "--no-pager")
	sc := bufio.NewScanner(strings.NewReader(claimShow))
	for sc.Scan() {
		line := sc.Text()
		if v, ok := strings.CutPrefix(line, "ActiveEnterTimestamp="); ok {
			a.ClaimSince = strings.TrimSpace(v)
		}
	}
	// Last heartbeat: timestamp of newest journal line (microseconds since epoch).
	j := runShort(ctx, "journalctl", "--user", "-u", "oci-a1-claim.service", "-n", "1", "-o", "json", "--no-pager")
	if j != "" {
		var entry map[string]any
		if json.Unmarshal([]byte(j), &entry) == nil {
			if s, ok := entry["__REALTIME_TIMESTAMP"].(string); ok {
				if us, err := strconv.ParseInt(s, 10, 64); err == nil {
					a.ClaimHeartbeat = time.UnixMicro(us).UTC().Format(time.RFC3339)
				}
			}
		}
	}

	units := []string{
		"polaharian-harvester.timer",
		"polaharian-autopilot.timer",
		"polaharian-retro.timer",
		"polaharian-longform.timer",
	}
	for _, u := range units {
		show := runShort(ctx, "systemctl", "--user", "show", u,
			"-p", "ActiveState", "-p", "NextElapseUSecRealtime", "-p", "LastTriggerUSec", "--no-pager")
		t := Timer{Name: strings.TrimSuffix(u, ".timer")}
		s := bufio.NewScanner(strings.NewReader(show))
		for s.Scan() {
			line := s.Text()
			if v, ok := strings.CutPrefix(line, "ActiveState="); ok {
				t.Active = strings.TrimSpace(v)
			} else if v, ok := strings.CutPrefix(line, "NextElapseUSecRealtime="); ok {
				t.Next = strings.TrimSpace(v)
			} else if v, ok := strings.CutPrefix(line, "LastTriggerUSec="); ok {
				t.Last = strings.TrimSpace(v)
			}
		}
		a.Timers = append(a.Timers, t)
	}
	return a
}

// Keep fmt referenced for future debug builds.
var _ = fmt.Sprintf
