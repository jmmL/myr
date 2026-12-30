//go:build js && wasm

// The page's fetch and EventSource, carried to gorged over in-memory connections.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"strings"
	"sync"
	"syscall/js"
)

type pipeAddr struct{}

func (pipeAddr) Network() string { return "pipe" }
func (pipeAddr) String() string  { return "local:80" }

type pipeListener struct{ conns chan net.Conn }

func newPipeListener() *pipeListener                  { return &pipeListener{conns: make(chan net.Conn)} }
func (l *pipeListener) Accept() (net.Conn, error)     { return <-l.conns, nil }
func (l *pipeListener) Close() error                  { return nil }
func (l *pipeListener) Addr() net.Addr                { return pipeAddr{} }
func (l *pipeListener) dial(ctx context.Context, _, _ string) (net.Conn, error) {
	a, b := net.Pipe()
	select {
	case l.conns <- b:
		return a, nil
	case <-ctx.Done():
		return nil, errors.New("server not accepting")
	}
}

// bridge sets globalThis.gorgeRequest(id, method, path, headersJSON, body) and gorgeAbort(id). Replies come back as
// gorgeReply(id, "head", json), gorgeReply(id, "chunk", Uint8Array)..., then gorgeReply(id, "end", error or "").
func bridge(l *pipeListener) {
	client := &http.Client{Transport: &http.Transport{DialContext: l.dial}}
	var mu sync.Mutex
	cancels := map[int]context.CancelFunc{}
	reply := func(id int, kind string, v any) { js.Global().Call("gorgeReply", id, kind, v) }
	js.Global().Set("gorgeRequest", js.FuncOf(func(_ js.Value, a []js.Value) any {
		id, method, path, hdr, body := a[0].Int(), a[1].String(), a[2].String(), a[3].String(), a[4].String()
		ctx, cancel := context.WithCancel(context.Background())
		mu.Lock()
		cancels[id] = cancel
		mu.Unlock()
		go func() {
			msg := ""
			defer func() {
				mu.Lock()
				delete(cancels, id)
				mu.Unlock()
				cancel()
				reply(id, "end", msg)
			}()
			var rd io.Reader
			if body != "" {
				rd = strings.NewReader(body)
			}
			req, err := http.NewRequestWithContext(ctx, method, "http://local"+path, rd)
			if err != nil {
				msg = err.Error()
				return
			}
			h := map[string]string{}
			if err := json.Unmarshal([]byte(hdr), &h); err != nil {
				msg = err.Error()
				return
			}
			for k, v := range h {
				req.Header.Set(k, v)
			}
			res, err := client.Do(req)
			if err != nil {
				msg = err.Error()
				return
			}
			defer res.Body.Close()
			rh := map[string]string{}
			for k := range res.Header {
				rh[k] = res.Header.Get(k)
			}
			head, _ := json.Marshal(map[string]any{"status": res.StatusCode, "headers": rh})
			reply(id, "head", string(head))
			buf := make([]byte, 64<<10)
			for {
				n, err := res.Body.Read(buf)
				if n > 0 {
					u := js.Global().Get("Uint8Array").New(n)
					js.CopyBytesToJS(u, buf[:n])
					reply(id, "chunk", u)
				}
				if err != nil {
					if err != io.EOF {
						msg = err.Error()
					}
					return
				}
			}
		}()
		return nil
	}))
	js.Global().Set("gorgeAbort", js.FuncOf(func(_ js.Value, a []js.Value) any {
		mu.Lock()
		defer mu.Unlock()
		if c := cancels[a[0].Int()]; c != nil {
			c()
		}
		return nil
	}))
}
