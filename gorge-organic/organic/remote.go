package organic

import (
	"bufio"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"math"
	"os"
	"os/exec"
	"sync"
)

// PipeModel is an Evaluator backed by a child process speaking organic/arena_model.py's pipe protocol.
type PipeModel struct {
	mu   sync.Mutex
	dir  string
	argv []string
	cmd  *exec.Cmd
	in   *bufio.Writer
	out  *bufio.Reader
	buf  []byte
}

// StartPipeModel starts argv (e.g. python organic/arena_model.py --ckpt X) in dir and waits for its ready line.
func StartPipeModel(dir string, argv ...string) (*PipeModel, error) {
	p := &PipeModel{dir: dir, argv: argv}
	if err := p.start(); err != nil {
		return nil, err
	}
	return p, nil
}

// start (re)starts the child and waits for its ready line.
func (p *PipeModel) start() error {
	if p.cmd != nil && p.cmd.Process != nil {
		p.cmd.Process.Kill()
		p.cmd.Wait()
	}
	cmd := exec.Command(p.argv[0], p.argv[1:]...)
	cmd.Dir = p.dir
	cmd.Stderr = os.Stderr
	w, err := cmd.StdinPipe()
	if err != nil {
		return err
	}
	r, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	if err := cmd.Start(); err != nil {
		return err
	}
	p.cmd, p.in, p.out = cmd, bufio.NewWriterSize(w, 1<<16), bufio.NewReaderSize(r, 1<<16)
	line, err := p.out.ReadBytes('\n')
	if err != nil {
		cmd.Process.Kill()
		return fmt.Errorf("organic pipe model: no ready line: %w", err)
	}
	var hello struct {
		Ready bool `json:"ready"`
	}
	if json.Unmarshal(line, &hello) != nil || !hello.Ready {
		cmd.Process.Kill()
		return fmt.Errorf("organic pipe model: bad ready line %q", line)
	}
	return nil
}

func (p *PipeModel) putI(v []int32) {
	for _, x := range v {
		p.buf = binary.LittleEndian.AppendUint32(p.buf, uint32(x))
	}
}

func (p *PipeModel) putF(v []float32) {
	for _, x := range v {
		p.buf = binary.LittleEndian.AppendUint32(p.buf, math.Float32bits(x))
	}
}

func (p *PipeModel) putDeck(r Row) {
	for k := 0; k < DeckK; k++ {
		var v int32
		if k < len(r.DeckI) {
			v = r.DeckI[k]
		}
		p.buf = binary.LittleEndian.AppendUint32(p.buf, uint32(v))
	}
	for k := 0; k < DeckK; k++ {
		var v float32
		if k < len(r.DeckN) {
			v = r.DeckN[k]
		}
		p.buf = binary.LittleEndian.AppendUint32(p.buf, math.Float32bits(v))
	}
}

// Eval sends r and reads the value and logits. A child that died (killed, crashed) is restarted once and asked again.
func (p *PipeModel) Eval(r Row, logits []float32) (float32, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	v, err := p.eval(r, logits)
	if err != nil {
		log.Printf("organic pipe model: %v; restarting the model process", err)
		if err := p.start(); err != nil {
			return 0, err
		}
		v, err = p.eval(r, logits)
	}
	return v, err
}

func (p *PipeModel) eval(r Row, logits []float32) (float32, error) {
	if len(logits) != r.NOpt {
		return 0, errors.New("organic pipe model: logits length")
	}
	p.buf = p.buf[:0]
	p.putI([]int32{int32(r.NTok), int32(r.NOpt)})
	p.putF(r.TokF)
	p.putI(r.TokI)
	p.putF(r.GloF)
	p.putI(r.GloI)
	p.putI(r.OptI)
	p.putF(r.OptF)
	p.putDeck(r) // exp 099: always DeckK ints then DeckK floats (zeros: no list)
	if _, err := p.in.Write(p.buf); err != nil {
		return 0, err
	}
	if err := p.in.Flush(); err != nil {
		return 0, err
	}
	n := 4 * (1 + r.NOpt)
	if cap(p.buf) < n {
		p.buf = make([]byte, n)
	}
	b := p.buf[:n]
	if _, err := io.ReadFull(p.out, b); err != nil {
		return 0, fmt.Errorf("organic pipe model: %w", err)
	}
	v := math.Float32frombits(binary.LittleEndian.Uint32(b))
	for j := range logits {
		logits[j] = math.Float32frombits(binary.LittleEndian.Uint32(b[4+4*j:]))
	}
	return v, nil
}

// Close stops the child.
func (p *PipeModel) Close() error {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.in.Flush()
	p.cmd.Process.Kill()
	return p.cmd.Wait()
}
