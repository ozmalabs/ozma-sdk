// SPDX-License-Identifier: GPL-3.0-only
// Offline verification in a fresh in-memory snapd assertions database.
package main

import (
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"github.com/snapcore/snapd/asserts"
	"github.com/snapcore/snapd/asserts/sysdb"
	"os"
)

func verify(image, bundle, expectedName, expectedID string) error {
	if expectedName == "" || expectedID == "" {
		return errors.New("expected snap name and ID are required")
	}
	db, err := asserts.OpenDatabase(&asserts.DatabaseConfig{Trusted: sysdb.Trusted(), Backstore: asserts.NewMemoryBackstore()})
	if err != nil {
		return err
	}
	f, err := os.Open(bundle)
	if err != nil {
		return err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() > 16<<20 {
		return errors.New("invalid assertion bundle")
	}
	batch := asserts.NewBatch(nil)
	if _, err = batch.AddStream(f); err != nil {
		return err
	}
	if err = batch.CommitTo(db, nil); err != nil {
		return err
	}
	digest, size, err := asserts.SnapFileSHA3_384(image)
	if err != nil {
		return err
	}
	a, err := db.Find(asserts.SnapRevisionType, map[string]string{"snap-sha3-384": digest, "provenance": "global-upload"})
	if err != nil {
		return err
	}
	rev := a.(*asserts.SnapRevision)
	if rev.SnapSize() != size {
		return errors.New("wrong snap size")
	}
	a, err = db.Find(asserts.SnapDeclarationType, map[string]string{"series": "16", "snap-id": rev.SnapID()})
	if err != nil {
		return err
	}
	declaration := a.(*asserts.SnapDeclaration)
	if declaration.SnapName() == "" {
		return errors.New("revoked declaration")
	}
	if string(declaration.SnapName()) != expectedName || string(rev.SnapID()) != expectedID {
		return errors.New("snap identity mismatch")
	}
	return json.NewEncoder(os.Stdout).Encode(map[string]any{"name": declaration.SnapName(), "snap_id": rev.SnapID(), "revision": rev.SnapRevision(), "size": size, "sha3_384": digest, "publisher": declaration.PublisherID()})
}

func main() {
	os.Unsetenv("SNAPPY_USE_STAGING_STORE")
	image := flag.String("snap", "", "local Snap")
	bundle := flag.String("assertions", "", "assertion stream")
	name := flag.String("expected-name", "", "expected snap name")
	id := flag.String("expected-snap-id", "", "expected snap ID")
	flag.Parse()
	if err := verify(*image, *bundle, *name, *id); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
