import numpy as np
import os
import fnmatch
import scipy.linalg as sp

# PCA
def makeTwoDim(monsters):
    # Reshape (n_landmarks, 3, n_subjects) to (3*n_landmarks, n_subjects) in Fortran order,
    # then center each row across subjects.
    i, j, k = monsters.shape
    tmp = monsters.reshape(i * j, k, order='F').astype(np.float64, copy=True)
    tmp -= np.mean(tmp, axis=1, keepdims=True)
    return tmp

def calcMean(vec):
    return vec.mean(axis=1)

def calcCov(vec):
    # Vectorized covariance: (X - mean) @ (X - mean).T / N
    # Matches the original convention of dividing by N (not N-1).
    i, j = vec.shape
    centered = vec - vec.mean(axis=1, keepdims=True)
    return (centered @ centered.T) / float(j)

def sortEig(eVal, eVec):
    i,j=eVec.shape
    ePair=list(range(j))
    for y in range(j):
      ePair[y]=[(np.abs(eVal[y]), eVec[:,y])]
      ePair[y].sort()
      ePair[y].reverse()
    return ePair

def pairEig(eVal, eVec):
    i,j=eVec.shape
    ePair=list(range(j))
    for y in range(j):
      ePair[y]=[(np.abs(eVal[y]), eVec[:,y])]
    return ePair

def makeTransformMatrix(ePair,pcA,pcB):
    tmp=ePair[0][0][1]
    i=tmp.shape
    i=i[0]
    vec1=ePair[pcA][0][1]
    vec2=ePair[pcB][0][1]

    transform=np.zeros((i,2))
    transform[:,0]=vec1.reshape(i).real
    transform[:,1]=vec2.reshape(i).real
    return transform

def plotTanProj(monsters,pcA,pcB):
    i, j, k = monsters.shape
    twoDim=makeTwoDim(monsters)
    mShape=calcMean(twoDim)
    covMatrix=calcCov(twoDim)
    if k > i * j:  # limit results returned if sample number is less than observations
      self.val, self.vec = sp.eigh(covMatrix)
    else:
      self.val, self.vec = sp.eigh(covMatrix, eigvals=(i * j - k, i * j - 1))
    eigVal=eigVal[::-1]
    eigVec=eigVec[:, ::-1]
    eigPair=pairEig(eigVal,eigVec)
    transform=makeTransformMatrix(eigPair,pcA,pcB)
    transform=np.transpose(transform)
    coords=np.dot(transform,twoDim)
    tmp=np.column_stack((coords[0,:],coords[1,:]))
    return tmp

def plotTanProj(monsters,eigSort,pcA,pcB):
    twoDim=makeTwoDim(monsters)
    transform=makeTransformMatrix(eigSort,pcA,pcB)
    transform=np.transpose(transform)
    coords=np.dot(transform,twoDim)
    tmp=np.column_stack((coords[0,:],coords[1,:]))
    return tmp

############## GPA original
#center shape by removing the mean of each column
def centerShape(shape):
    shape=shape-shape.mean(axis=0)
    return shape

#scale shape by divinding by frobinius norm
def scaleShape(shape):
    shape=shape/np.linalg.norm(shape)
    return shape

#align one shape to a reference shape, solely by rotation
def alignShape(refShape,shape):
    """
    Align the shape to the mean.
    """
    u,s,v=sp.svd(np.dot(np.transpose(refShape),shape), full_matrices=True)
    rotationMatrix=np.dot(np.transpose(v), np.transpose(u))
    shape=np.dot(shape,rotationMatrix)
    return shape

def meanShape(monsters):
    return monsters.mean(axis=2)

def procDist(monsters,mshape):
    i,j,k=monsters.shape
    procDists=np.zeros(k)
    for x in range(k):
      tmp=monsters[:,:,x]-mshape
      procDists[x]=np.linalg.norm(tmp,'fro')
    return procDists

################# GPA update

# ---------------------------------------------------------------------------
# Sliding semilandmark GPA
#
# REFERENCE IMPLEMENTATION / ACKNOWLEDGMENT
#   This is a faithful Python port of the sliding-semilandmark Generalized
#   Procrustes Analysis in the R package **geomorph** (Adams, Collyer, Kaliontzopoulou
#   & Baken), which is the reference implementation that was ported here.
#   Specifically, it reproduces geomorph's gpagen() and its supporting routines:
#     - gpagen                     R/gpagen.r
#     - pGpa.wSliders, BE.slide, procD.slide, semilandmarks.slide.BE/.ProcD,
#       Ltemplate / LtemplateApprox, getSurfPCs, getU_s, tangents, orp
#                                  R/geomorph.support.code.r
#     - center.scale, cs.scale, apply.pPsup, fast.ginv (from RRPP, Collyer &
#       Adams)          RRPP/R/shared.support.code.r
#   Source: https://github.com/geomorphR/geomorph (Stable branch, v4.0.10).
#   geomorph is distributed under the GPL; see that project for its license and
#   the underlying methods (Bookstein 1997; Gunz et al. 2005; Rohlf 2010).
#
# Semilandmarks are slid along curve tangents and/or within surface tangent
# planes to minimize either bending energy (BE, geomorph ProcD=FALSE, the
# geomorph default) or Procrustes distance (ProcD, geomorph ProcD=TRUE).
#
# SCOPE: the GPA module deliberately exposes SURFACE sliding only.  The curves=
# argument below is part of the faithful port and is fully implemented, but
# GPA.py never passes it.  That is a design decision, not an oversight -- do not
# "finish" it by wiring curve sliders into the module UI.
#
# Convention: landmark arrays are (p, k, n) = (landmarks, dims, specimens);
# each specimen is a (p, k) matrix.  This block is self-contained and does not
# alter the fixed-landmark GPA path (runGPA / runGPANoScale) when no
# semilandmarks are supplied.  Verified to reproduce geomorph 4.0.10 to
# machine precision on the mouse-skull test data (3D).
# ---------------------------------------------------------------------------

def _gm_center(x):
    return x - x.mean(axis=0, keepdims=True)

def _gm_csize(x):
    c = _gm_center(np.asarray(x, dtype=float))
    return np.sqrt(np.sum(c * c))

def _gm_cs_scale(x):
    return x / _gm_csize(x)

def _gm_center_scale(x):
    c = _gm_center(np.asarray(x, dtype=float))
    cs = np.sqrt(np.sum(c * c))
    return c / cs, cs

def _gm_rotate_onto(M_rot, y_rot, y_full):
    # Partial Procrustes rotation of y_full onto M using the rot.pts subset.
    k = y_full.shape[1]
    MY = M_rot.T @ y_rot
    U, _, Vt = np.linalg.svd(MY)
    sgn = np.sign(np.linalg.det(MY))
    if sgn == 0:
        sgn = 1.0
    U[:, k - 1] = U[:, k - 1] * sgn
    R = U @ Vt
    return y_full @ R.T

def _gm_apply_pPsup(M, Ya, rot_pts):
    Ms = _gm_cs_scale(M)
    return [_gm_rotate_onto(Ms[rot_pts, :], y[rot_pts, :], y) for y in Ya]

def _gm_pairwise_dist(Mr):
    diff = Mr[:, None, :] - Mr[None, :, :]
    return np.sqrt(np.sum(diff * diff, axis=2))

def _gm_Ltemplate(Mr, approx=False):
    # Inverse of the thin-plate-spline bending-energy matrix (top-left p x p
    # block).  3D kernel P = Euclidean distance (biharmonic |r|); 2D = r^2 log r.
    Mr = np.asarray(Mr, dtype=float)
    p, k = Mr.shape
    P = _gm_pairwise_dist(Mr)
    if k == 2:
        with np.errstate(divide='ignore', invalid='ignore'):
            P = P ** 2 * np.log(P)
        P[~np.isfinite(P)] = 0.0
    Q = np.hstack([np.ones((p, 1)), Mr])
    L = np.zeros((p + k + 1, p + k + 1))
    L[:p, :p] = P
    L[:p, p:] = Q
    L[p:, :p] = Q.T
    L = 0.5 * (L + L.T)
    if approx:
        np.fill_diagonal(L, 1e-4 * np.std(L, ddof=1))
    try:
        Linv = np.linalg.solve(L, np.eye(L.shape[0]))
    except np.linalg.LinAlgError:
        Linv = -np.linalg.pinv(L)
    return Linv[:p, :p]

def _gm_getSurfPCs(y, surf):
    # Local tangent-plane basis (top two PCs) at each surface semilandmark,
    # sign-matched to the specimen's global PC axes (geomorph getSurfPCs).
    y = np.asarray(y, dtype=float)
    p, k = y.shape
    Vt = np.linalg.svd(_gm_center(y), full_matrices=True)[2]
    d = _gm_pairwise_dist(y)
    pc_dir = [np.zeros((k, k)) for _ in range(p)]
    surf_set = {int(s) for s in surf}
    for j in range(p):
        if j not in surf_set:
            continue
        nn = np.argsort(d[:, j], kind='stable')[:5]   # 5 nearest incl self
        x = _gm_center(y[nn, :])
        pc = np.linalg.svd(x, full_matrices=True)[2]
        s = np.sign(np.array([Vt[:, i] @ pc[:, i] for i in range(k)]))
        s[s == 0] = 1.0
        pc_dir[j] = pc * s[:, None]
    p1 = np.array([m[0, :] for m in pc_dir])
    p2 = np.array([m[1, :] for m in pc_dir])
    return p1, p2

def _gm_tangents(curves, x, scaled=True):
    # Curve tangent direction at each slider, from its two flanking landmarks.
    x = np.asarray(x, dtype=float)
    ts = x[curves[:, 2], :] - x[curves[:, 0], :]
    if scaled:
        norm = np.sqrt(np.sum(ts * ts, axis=1, keepdims=True))
        norm[norm == 0] = 1.0
        ts = ts / norm
    y = np.zeros_like(x)
    y[curves[:, 1], :] = ts
    return y

def _gm_getU_s(y, tans, surf, BEp, m, k):
    # Sliding-direction basis U (m*k x ncols); zero columns dropped.
    if tans is not None and surf is None:
        U = np.zeros((m * k, m))
    elif tans is None and surf is not None:
        U = np.zeros((m * k, 2 * m))
    else:
        U = np.zeros((m * k, 3 * m))
    if BEp is None:
        BEp = np.arange(m)
    BEp = np.asarray(BEp)
    if tans is not None:
        for ax in range(k):
            U[ax * m:(ax + 1) * m, 0:m] = np.diag(tans[BEp, ax])
    if surf is not None:
        tp = m if (tans is not None) else 0
        p1, p2 = _gm_getSurfPCs(y, surf)
        p1b = p1[BEp, :]
        p2b = p2[BEp, :]
        for ax in range(k):
            U[ax * m:(ax + 1) * m, tp:tp + m] = np.diag(p1b[:, ax])
            U[ax * m:(ax + 1) * m, tp + m:tp + 2 * m] = np.diag(p2b[:, ax])
    keep = np.where(np.sum(U * U, axis=0) != 0)[0]
    return U[:, keep]

def _gm_slide_BE(y, tans, surf, ref, Lk, appBE, BEp):
    y = np.asarray(y, dtype=float)
    yc = y - ref
    p, k = yc.shape
    m = len(BEp) if appBE else p
    if m == p:
        appBE = False
    if not appBE:
        BEp = np.arange(p)
    yvec = yc[BEp, :].reshape(-1, order='F')
    U = _gm_getU_s(y, tans, surf, BEp, m, k)
    tULk = U.T @ Lk
    mid = tULk @ U
    mid = 0.5 * (mid + mid.T)
    # mid is PSD but can be exactly singular for legitimate configurations:
    # the bending-energy operator has a (k+1)-per-axis null space (the affine
    # part), so it goes singular whenever the sliding directions span into it
    # (coincident semilandmarks, near-coplanar points, or too many sliders for
    # the landmark count).  geomorph falls back to a generalized inverse here
    # for the same reason; mirror that instead of raising out of Execute GPA.
    try:
        coef = np.linalg.solve(mid, tULk @ yvec)
    except np.linalg.LinAlgError:
        coef = np.linalg.pinv(mid) @ (tULk @ yvec)
    res = (U @ coef).reshape(m, k, order='F')
    if appBE:
        temp = np.zeros((p, k))
        temp[BEp, :] = res
    else:
        temp = res
    return y - temp

def _gm_slide_ProcD(y, tans, surf, ref):
    y = np.asarray(y, dtype=float)
    yc = y - ref
    p, k = yc.shape
    U = _gm_getU_s(y, tans, surf, None, p, k)
    yvec = yc.reshape(-1, order='F')
    res = (U @ (U.T @ yvec)).reshape(p, k, order='F')
    return y - res

def _gm_sum_list(Ya):
    S = np.zeros_like(Ya[0])
    for y in Ya:
        S = S + y
    return S

def _gm_BE_slide(curves, surf, rot_pts, Ya, ref, appBE, sen, max_iter, tol):
    n = len(Ya)
    p, k = Ya[0].shape
    it = 1
    slid0 = Ya
    ss0 = np.sum(_gm_sum_list(Ya)[rot_pts, :] ** 2) / n
    Q = ss0
    if not isinstance(sen, (int, float)):
        sen = 0.5
    if sen < 0.1:
        sen = 0.1
    if sen >= 1:
        appBE = False
    if appBE:
        BEp = []
        if curves is not None:
            BEp += list(np.unique(curves.reshape(-1)))
        if surf is not None:
            BEp += list(np.asarray(surf))
        Up = np.round(np.linspace(1, p, int(round(p * sen)))).astype(int) - 1
        BEp = np.array(sorted(set(list(BEp) + list(Up))))
    else:
        BEp = np.arange(p)
    doTans = curves is not None
    while Q > tol:
        it += 1
        tans_list = ([_gm_tangents(curves, y, True) for y in slid0]
                     if doTans else [None] * n)
        L = _gm_Ltemplate(ref[BEp, :], approx=True) if appBE else _gm_Ltemplate(ref)
        Lk = np.kron(np.eye(k), L)
        slid = [_gm_slide_BE(slid0[j], tans_list[j], surf, ref, Lk, appBE, BEp)
                for j in range(n)]
        ss = np.sum(_gm_sum_list(slid)[rot_pts, :] ** 2) / n
        slid0 = _gm_apply_pPsup(ref, slid, rot_pts)
        ref = _gm_cs_scale(_gm_sum_list(slid0) / n)
        Q = abs(ss0 - ss)
        ss0 = ss
        if it >= max_iter:
            break
    return slid0, ref, it + 1, Q

def _gm_procD_slide(curves, surf, rot_pts, Ya, ref, max_iter, tol):
    n = len(Ya)
    p, k = Ya[0].shape
    it = 1
    slid0 = Ya
    ss0 = np.sum(_gm_sum_list(Ya)[rot_pts, :] ** 2) / n
    Q = ss0
    doTans = curves is not None
    while Q > tol:
        it += 1
        tans_list = ([_gm_tangents(curves, y, True) for y in slid0]
                     if doTans else [None] * n)
        slid = [_gm_slide_ProcD(slid0[j], tans_list[j], surf, ref) for j in range(n)]
        ss = np.sum(_gm_sum_list(slid)[rot_pts, :] ** 2) / n
        slid0 = _gm_apply_pPsup(ref, slid, rot_pts)
        ref = _gm_cs_scale(_gm_sum_list(slid0) / n)
        Q = abs(ss0 - ss)
        ss0 = ss
        if it >= max_iter:
            break
    return slid0, ref, it + 1, Q

def _gm_orp(Y):
    # Orthogonal projection of aligned coords into the tangent space at the mean.
    n = len(Y)
    p, k = Y[0].shape
    Mc, _ = _gm_center_scale(_gm_sum_list(Y) / n)
    Y1 = Mc.reshape(-1, order='F')
    mat = np.array([y.reshape(-1, order='F') for y in Y])
    Ipk = np.eye(p * k)
    Xp = mat @ (Ipk - np.outer(Y1, Y1)) + np.outer(np.ones(n), Y1)
    return [Xp[j, :].reshape(p, k, order='F') for j in range(n)]

# ---------------------------------------------------------------------------
# Surface-aware sliding (SlicerMorph; NOT part of the geomorph port above)
#
# Sliding minimises an objective (bending energy or Procrustes distance) with
# every surface semilandmark constrained to lie on its specimen's surface and
# the fixed landmarks held in place.  The geomorph routine above estimates the
# tangent plane from each point's nearest landmarks and never consults the
# mesh, so slid points leave the surface.  This loop is the same iteration
# (slide, superimpose, update the mean) with two switches:
#   tangentSource='mesh'      tangent plane = plane orthogonal to the mesh
#                             normal at the point's closest surface point
#                ='neighbors' geomorph's 5-nearest-landmark estimate
#   projectToSurface=True     after each slide, move each slid semilandmark to
#                             its closest point on the specimen's mesh
#                             (Gunz, Mitteroecker & Bookstein 2005)
# With tangentSource='neighbors' and projectToSurface=False it reproduces the
# geomorph port exactly.
#
# Meshes and landmarks must be in the same frame (Slicer RAS): pass the
# vtkPolyData of models loaded with Slicer and landmarks read with Slicer.
# Each specimen keeps its own similarity frame (centroid, centroid size,
# accumulated rotation) so slid points can be mapped back to the mesh.
# ---------------------------------------------------------------------------

class SurfaceProjector:
    """Closest-point projection and surface normals on one specimen mesh."""

    def __init__(self, polyData):
        import vtk
        tri = vtk.vtkTriangleFilter()
        tri.SetInputData(polyData)
        normals = vtk.vtkPolyDataNormals()
        normals.SetInputConnection(tri.GetOutputPort())
        normals.ComputePointNormalsOn()
        normals.ComputeCellNormalsOff()
        normals.SplittingOff()
        normals.ConsistencyOn()
        normals.Update()
        self.mesh = vtk.vtkPolyData()
        self.mesh.DeepCopy(normals.GetOutput())
        from vtk.util.numpy_support import vtk_to_numpy
        self.pointNormals = vtk_to_numpy(self.mesh.GetPointData().GetNormals()).astype(float)
        self.locator = vtk.vtkStaticCellLocator()
        self.locator.SetDataSet(self.mesh)
        self.locator.BuildLocator()
        self._vtk = vtk

    def closest(self, points):
        """Return (closestPoints, unitNormals) for an (m, 3) array of points.
        A normal is NaN where the surface normal is undefined (degenerate faces)."""
        vtk = self._vtk
        pts = np.asarray(points, dtype=float)
        m = len(pts)
        proj = np.zeros((m, 3))
        nrm = np.full((m, 3), np.nan)
        cell = vtk.vtkGenericCell()
        cellId = vtk.reference(0)
        subId = vtk.reference(0)
        dist2 = vtk.reference(0.0)
        cp = [0.0, 0.0, 0.0]
        pcoords = [0.0, 0.0, 0.0]
        weights = [0.0, 0.0, 0.0]
        tmp = [0.0, 0.0, 0.0]
        for i in range(m):
            self.locator.FindClosestPoint(pts[i], cp, cell, cellId, subId, dist2)
            proj[i] = cp
            ids = [cell.GetPointId(k) for k in range(cell.GetNumberOfPoints())]
            n = None
            if len(ids) == 3 and cell.EvaluatePosition(cp, tmp, subId, pcoords, dist2, weights) >= 0:
                w = np.asarray(weights[:3])
                if np.all(np.isfinite(w)):
                    n = w @ self.pointNormals[ids]
            if n is None or not np.all(np.isfinite(n)) or np.linalg.norm(n) < 1e-12:
                n = self.pointNormals[ids].mean(axis=0) if ids else np.zeros(3)
            norm = np.linalg.norm(n)
            if np.isfinite(norm) and norm > 1e-12:
                nrm[i] = n / norm
        return proj, nrm


def _tangentBasisFromNormals(normals):
    """Two orthonormal tangent vectors per row normal (rows of NaN stay NaN)."""
    n = np.asarray(normals, dtype=float)
    helper = np.zeros_like(n)
    useX = np.abs(n[:, 0]) < 0.9
    helper[useX, 0] = 1.0
    helper[~useX, 1] = 1.0
    t1 = np.cross(n, helper)
    t1 /= np.linalg.norm(t1, axis=1, keepdims=True)
    t2 = np.cross(n, t1)
    return t1, t2


def _rotationOnto(M_rot, y_rot):
    """Rotation R (k x k) such that y @ R.T is the partial Procrustes fit of y
    onto M (same arithmetic as _gm_rotate_onto)."""
    k = y_rot.shape[1]
    MY = M_rot.T @ y_rot
    U, _, Vt = np.linalg.svd(MY)
    sgn = np.sign(np.linalg.det(MY))
    if sgn == 0:
        sgn = 1.0
    U[:, k - 1] = U[:, k - 1] * sgn
    return U @ Vt


def _surfPCsFor(y, surf, tangentSource, projector, Xphys, R):
    """(p1, p2) tangent basis rows in the aligned frame for one specimen."""
    if tangentSource != 'mesh':
        return _gm_getSurfPCs(y, surf)
    p, k = y.shape
    _, nrm = projector.closest(Xphys[surf])
    t1, t2 = _tangentBasisFromNormals(nrm @ R.T)   # rotate normals into the aligned frame
    bad = ~np.all(np.isfinite(t1), axis=1)
    if bad.any():   # undefined mesh normal: fall back to the neighbour estimate for that point
        q1, q2 = _gm_getSurfPCs(y, surf)
        t1[bad] = q1[surf][bad]
        t2[bad] = q2[surf][bad]
    p1 = np.zeros((p, k))
    p2 = np.zeros((p, k))
    p1[surf] = t1
    p2[surf] = t2
    return p1, p2


def _slideOnce(y, ref, L, surf, surfPCs, useProcD):
    """One sliding step of configuration y toward ref.

    Same solution as geomorph's BE.slide / procD.slide with surface sliders,
    computed without forming the (pk x 2m) direction matrix U: each column of
    U has one point's tangent vector and zeros elsewhere, so
      U' Lk U  = [[(T1 T1')*L_SS, (T1 T2')*L_SS], [(T2 T1')*L_SS, (T2 T2')*L_SS]]
      U' Lk y  = rows of (L y)_S dotted with T1 and T2
    (L = bending-energy matrix, S = surface sliders, * = elementwise).
    """
    y = np.asarray(y, dtype=float)
    yc = y - ref
    p1, p2 = surfPCs
    T1 = p1[surf]
    T2 = p2[surf]
    if useProcD:
        a1 = np.sum(yc[surf] * T1, axis=1)
        a2 = np.sum(yc[surf] * T2, axis=1)
        out = y.copy()
        out[surf] -= a1[:, None] * T1 + a2[:, None] * T2
        return out
    LSS = L[np.ix_(surf, surf)]
    Ly = (L @ yc)[surf]
    mid = np.block([[(T1 @ T1.T) * LSS, (T1 @ T2.T) * LSS],
                    [(T2 @ T1.T) * LSS, (T2 @ T2.T) * LSS]])
    mid = 0.5 * (mid + mid.T)
    b = np.concatenate([np.sum(Ly * T1, axis=1), np.sum(Ly * T2, axis=1)])
    try:
        coef = np.linalg.solve(mid, b)
    except np.linalg.LinAlgError:
        coef = np.linalg.pinv(mid) @ b
    m = len(surf)
    out = y.copy()
    out[surf] -= coef[:m, None] * T1 + coef[m:, None] * T2
    return out


def checkSurfaceFrame(allLandmarkSets, surfaceIndices, surfaces, tolerance=0.05):
    """Median distance of each specimen's surface semilandmarks to its mesh,
    relative to the configuration's RMS radius.  Raises ValueError when any
    specimen exceeds tolerance, which almost always means landmarks and meshes
    are in different frames (e.g. LPS vs RAS) or the files are mismatched."""
    A = np.asarray(allLandmarkSets, dtype=float)
    surf = np.asarray(surfaceIndices, dtype=int)
    ratios = []
    for j in range(A.shape[2]):
        X = A[:, :, j]
        proj, _ = _projectorFor(surfaces, j).closest(X[surf])
        radius = np.sqrt(np.mean(np.sum((X - X.mean(axis=0)) ** 2, axis=1)))
        ratios.append(np.median(np.linalg.norm(proj - X[surf], axis=1)) / radius)
    ratios = np.asarray(ratios)
    bad = np.where(ratios > tolerance)[0]
    if len(bad):
        raise ValueError(
            f"Semilandmarks of {len(bad)} specimen(s) (first: index {bad[0]}) lie far from "
            f"their surface (median distance {ratios[bad[0]]:.2f} x configuration radius). "
            "Check that each mesh matches its landmark file and that both were loaded with Slicer.")
    return ratios


def _beSign(k):
    """Sign that makes trace(D' L D) the (non-negative) bending energy.  The 3D
    kernel |r| is conditionally negative definite, so for k == 3 the
    _gm_Ltemplate block is negative semi-definite and the energy is -trace(D' L D);
    the 2D kernel r^2 log r gives a positive semi-definite block.  The closed-form
    slide only solves for the stationary point and does not depend on the sign."""
    return -1.0 if k == 3 else 1.0


def _slideObjective(y, ref, L, useProcD):
    """Bending energy of the TPS from ref to y (D = y - ref), or the squared
    Procrustes distance ||y - ref||^2.  Both are >= 0."""
    D = y - ref
    if useProcD:
        return float(np.sum(D * D))
    return _beSign(y.shape[1]) * float(np.sum(D * (L @ D)))


def _gradientStep(y, ref, L, surf, surfPCs, useProcD, projectFn, maxHalvings=20):
    """One projected-gradient step on the sliding objective.

    The gradient (2 L D for bending energy, 2 D for Procrustes distance; D = y - ref)
    is restricted to the surface semilandmarks and to each one's tangent plane.
    The step length minimises the objective along that direction (exact for
    these quadratic objectives); the moved points are then put back on the
    surface by projectFn.  If the objective does not decrease, the step is
    halved; after maxHalvings failures y is returned unchanged.
    Returns (newY, objectiveBefore, objectiveAfter).
    """
    p1, p2 = surfPCs
    T1 = p1[surf]
    T2 = p2[surf]
    D = y - ref
    sgn = _beSign(y.shape[1])
    G = 2.0 * D if useProcD else 2.0 * sgn * (L @ D)
    g = G[surf]
    gT = np.sum(g * T1, axis=1)[:, None] * T1 + np.sum(g * T2, axis=1)[:, None] * T2
    step = np.zeros_like(y)
    step[surf] = gT
    gg = float(np.sum(step * step))
    f0 = _slideObjective(y, ref, L, useProcD)
    if gg == 0.0:
        return y, f0, f0
    curv = 2.0 * gg if useProcD else 2.0 * sgn * float(np.sum(step * (L @ step)))
    eta = gg / curv if curv > 0 else 1.0
    for _ in range(maxHalvings):
        yNew = y - eta * step
        if projectFn is not None:
            yNew = projectFn(yNew)
        f1 = _slideObjective(yNew, ref, L, useProcD)
        if f1 < f0:
            return yNew, f0, f1
        eta *= 0.5
    return y, f0, f0


def _projectorFor(surfaces, j):
    s = surfaces[j]
    if isinstance(s, SurfaceProjector):
        return s
    if callable(s):
        s = s()
    projector = SurfaceProjector(s)
    return projector


def slideOnSurfaces(allLandmarkSets, surfaceIndices, surfaces, slidingMethod='BE',
                    tangentSource='mesh', projectToSurface=True, rot_pts=None,
                    max_iter=10, tol=1e-4, keepSurfaces=True, checkFrame=True,
                    solver='closed', tolMove=1e-5, iterCallback=None):
    """Sliding semilandmark GPA with the surface constraint enforced.

    allLandmarkSets : (p, 3, n) landmarks in each specimen's own (Slicer RAS) frame.
    surfaceIndices  : 0-based indices of the surface semilandmarks; all other
                      points are fixed landmarks and never move.
    surfaces        : length-n sequence; each item is a vtkPolyData, a
                      SurfaceProjector, or a zero-argument callable returning a
                      vtkPolyData (loaded on demand).
    slidingMethod   : 'BE' (bending energy) or 'ProcD' (Procrustes distance).
    tangentSource   : 'mesh' or 'neighbors' (see the section header).
    projectToSurface: project slid semilandmarks onto the mesh after each slide.
    keepSurfaces    : keep every mesh's locator in memory (fast); False rebuilds
                      it each time (for large samples of large meshes).
    solver          : 'closed' -- each iteration moves every specimen to the
                      minimiser of the objective on its tangent planes (geomorph's
                      one-step solve), stopping on geomorph's criterion (tol);
                      'gradient' -- each iteration takes one projected-gradient
                      step per specimen (_gradientStep), stopping when the mean
                      semilandmark displacement of the iteration falls below
                      tolMove (in the landmarks' units, e.g. mm).
    Both solvers re-superimpose and update the mean after every iteration and stop
    at max_iter at the latest.
    iterCallback    : optional function(iteration, physicalList) called after
                      every iteration (e.g. to record a trajectory).
    Returns a dict with 'aligned' (list of (p, 3) Procrustes coordinates, before
    the tangent-space projection), 'mean', 'physical' (list of (p, 3) slid
    coordinates in each specimen's own frame), 'iterations', 'Q', and 'history'
    (per iteration: mean semilandmark displacement in the landmarks' units, the
    summed objective, and the squared distance between the unit-size mean shapes
    before and after the iteration).
    """
    if solver not in ('closed', 'gradient'):
        raise ValueError("solver must be 'closed' or 'gradient'")
    A = np.asarray(allLandmarkSets, dtype=float)
    p, k, n = A.shape
    if k != 3:
        raise ValueError("Surface-aware sliding needs 3D landmarks.")
    if len(surfaces) != n:
        raise ValueError(f"{len(surfaces)} surfaces given for {n} specimens.")
    surf = np.asarray([int(s) for s in surfaceIndices])
    if rot_pts is None:
        rot_pts = np.arange(p)
    rot_pts = np.asarray(rot_pts)
    useProcD = str(slidingMethod).upper().startswith('PROC')
    needMesh = (tangentSource == 'mesh') or projectToSurface

    cache = {}
    def projector(j):
        if not needMesh:
            return None
        if j in cache:
            return cache[j]
        pr = _projectorFor(surfaces, j)
        if keepSurfaces:
            cache[j] = pr
        return pr

    if needMesh and checkFrame:
        checkSurfaceFrame(A, surf, [projector(j) if keepSurfaces else surfaces[j] for j in range(n)])

    # Each specimen's frame: aligned y = ((X - c) / cs) @ R.T
    X = [A[:, :, j].copy() for j in range(n)]
    c = [x.mean(axis=0) for x in X]
    cs = [np.sqrt(np.sum((x - cj) ** 2)) for x, cj in zip(X, c)]
    Y = [(x - cj) / s for x, cj, s in zip(X, c, cs)]
    R = []
    Y0 = Y[0]
    for j in range(n):
        Rj = _rotationOnto(_gm_cs_scale(Y0)[rot_pts], Y[j][rot_pts])
        R.append(Rj)
        Y[j] = Y[j] @ Rj.T
    ref = _gm_sum_list(Y) / n

    toPhys = lambda y, j: (y @ R[j]) * cs[j] + c[j]
    toAligned = lambda x, j: ((x - c[j]) / cs[j]) @ R[j].T

    it = 1
    ss0 = np.sum(_gm_sum_list(Y)[rot_pts, :] ** 2) / n
    Q = ss0
    history = []
    while True:
        if solver == 'closed' and not Q > tol:
            break
        it += 1
        L = None if useProcD else _gm_Ltemplate(ref)
        slid = []
        moved = 0.0
        objective = 0.0
        for j in range(n):
            pr = projector(j)
            xBefore = toPhys(Y[j], j)
            surfPCs = _surfPCsFor(Y[j], surf, tangentSource, pr, xBefore, R[j])
            if projectToSurface:
                def projectFn(yy, j=j, pr=pr):
                    xx = toPhys(yy, j)
                    xx[surf], _ = pr.closest(xx[surf])
                    return toAligned(xx, j)
            else:
                projectFn = None
            if solver == 'gradient':
                ys, _, fAfter = _gradientStep(Y[j], ref, L, surf, surfPCs, useProcD, projectFn)
            else:
                ys = _slideOnce(Y[j], ref, L, surf, surfPCs, useProcD)
                if projectFn is not None:
                    ys = projectFn(ys)
                fAfter = _slideObjective(ys, ref, L, useProcD)
            objective += fAfter
            moved += float(np.mean(np.linalg.norm(toPhys(ys, j)[surf] - xBefore[surf], axis=1)))
            slid.append(ys)
        refBefore = _gm_cs_scale(ref)
        ss = np.sum(_gm_sum_list(slid)[rot_pts, :] ** 2) / n
        Ms = _gm_cs_scale(ref)
        for j in range(n):
            Rk = _rotationOnto(Ms[rot_pts], slid[j][rot_pts])
            Y[j] = slid[j] @ Rk.T
            R[j] = Rk @ R[j]
        ref = _gm_cs_scale(_gm_sum_list(Y) / n)
        history.append((moved / n, objective, float(np.sum((ref - refBefore) ** 2))))
        Q = abs(ss0 - ss)
        ss0 = ss
        if iterCallback is not None:
            iterCallback(len(history), [toPhys(Y[j], j) for j in range(n)])
        if it >= max_iter:
            break
        if solver == 'gradient' and history[-1][0] < tolMove:
            break
    physical = [toPhys(Y[j], j) for j in range(n)]
    return {'aligned': Y, 'mean': ref, 'physical': physical, 'iterations': it + 1, 'Q': Q,
            'history': history}


def runGPAWithSliders(allLandmarkSets, surfaceIndices=None, curves=None,
                      slidingMethod='BE', rot_pts=None, max_iter=10, tol=1e-4,
                      doProjection=True, surfaces=None, tangentSource='mesh',
                      projectToSurface=True, keepSurfaces=True, checkFrame=True,
                      iterCallback=None, surfaceResult=None):
    """Generalized Procrustes Analysis with sliding semilandmarks (geomorph gpagen).

    allLandmarkSets : (p, k, n) landmark array (modified copy is used).
    surfaceIndices  : 0-based indices of SURFACE semilandmarks (geomorph surfaces=).
    curves          : optional (nCurve, 3) int array of (before, slider, after)
                      0-based indices for CURVE semilandmarks (geomorph curves=).
    slidingMethod   : 'BE' -> minimize bending energy (geomorph default);
                      'ProcD' -> minimize Procrustes distance.
    surfaces        : optional length-n sequence of specimen meshes (see
                      slideOnSurfaces).  When given, sliding keeps the surface
                      semilandmarks on the meshes (tangentSource,
                      projectToSurface); curves are not supported on this path.
    keepSurfaces, checkFrame, iterCallback : passed to slideOnSurfaces.
    surfaceResult   : optional dict; on the surface path it is filled with the
                      slideOnSurfaces result ('physical', 'iterations', 'history', ...),
                      so callers can recover each specimen's slid points in its
                      own frame.
    Returns (coords, meanShape) with coords shaped (p, k, n), matching runGPA.
    """
    A = np.asarray(allLandmarkSets, dtype=float)
    p, k, n = A.shape
    Y = [A[:, :, j].copy() for j in range(n)]

    surf = None
    if surfaceIndices is not None and len(surfaceIndices) > 0:
        surf = np.asarray([int(s) for s in surfaceIndices])
    if curves is not None and len(curves) > 0:
        curves = np.asarray(curves, dtype=int)
    else:
        curves = None
    if rot_pts is None:
        rot_pts = np.arange(p)
    rot_pts = np.asarray(rot_pts)

    useProcD = str(slidingMethod).upper().startswith('PROC')
    if surfaces is not None:
        if curves is not None:
            raise ValueError("Curve sliders are not supported with surface-aware sliding.")
        result = slideOnSurfaces(A, surf, surfaces, slidingMethod=slidingMethod,
                                 tangentSource=tangentSource,
                                 projectToSurface=projectToSurface, rot_pts=rot_pts,
                                 max_iter=max_iter, tol=tol, keepSurfaces=keepSurfaces,
                                 checkFrame=checkFrame, iterCallback=iterCallback)
        if surfaceResult is not None:
            surfaceResult.update(result)
        coords = result['aligned']
    else:
        Yc = [_gm_center_scale(y) for y in Y]
        Ya = [c for (c, _) in Yc]
        Ya = _gm_apply_pPsup(Ya[0], Ya, rot_pts)
        M = _gm_sum_list(Ya) / n
        if useProcD:
            coords, M, _, _ = _gm_procD_slide(curves, surf, rot_pts, Ya, M, max_iter, tol)
        else:
            coords, M, _, _ = _gm_BE_slide(curves, surf, rot_pts, Ya, M,
                                           False, 0.5, max_iter, tol)

    if doProjection:
        coords = _gm_orp(coords)
    meanShapeOut = _gm_sum_list(coords) / n
    outCoords = np.stack(coords, axis=2)   # (p, k, n)
    # Write the aligned coordinates back into the caller's array, mirroring the
    # in-place behavior of the fixed-landmark runGPA / runGPANoScale paths. This
    # keeps a reused reference (e.g. LMData.lmOrig) on the same unit-centroid-size
    # scale as the returned coords / mean, so downstream code such as
    # calcLMVariation() does not mix raw and scaled units.
    try:
        allLandmarkSets[...] = outCoords
        return allLandmarkSets, meanShapeOut
    except (TypeError, ValueError, AttributeError):
        return outCoords, meanShapeOut


def runGPA(allLandmarkSets, semiLandmarkIndices=None, slidingMethod='BE', curves=None,
           **surfaceOptions):
  """surfaceOptions (surfaces, keepSurfaces, checkFrame, iterCallback,
  surfaceResult) are passed to runGPAWithSliders and only apply when sliding."""
  if semiLandmarkIndices:
    return runGPAWithSliders(allLandmarkSets, surfaceIndices=semiLandmarkIndices,
                             curves=curves, slidingMethod=slidingMethod, **surfaceOptions)
  i,j,k=allLandmarkSets.shape
  for index in range(k):
    landmarkSet=allLandmarkSets[:,:,index]
    tempSet = applyCenterScale(landmarkSet)
    allLandmarkSets[:,:,index]=tempSet
  allLandmarkSets = procrustesAlign(allLandmarkSets[:,:,0],allLandmarkSets)
  initialMeanShape=meanShape(allLandmarkSets)
  initialMeanShape = scaleShape(initialMeanShape)
  diff=1
  tries=0
  while diff>0.0001 and tries<5:
    allLandmarkSets = procrustesAlign(initialMeanShape,allLandmarkSets)
    currentMeanShape=meanShape(allLandmarkSets)
    diff=np.linalg.norm(initialMeanShape-currentMeanShape)
    initialMeanShape=currentMeanShape
    tries=tries+1
  return allLandmarkSets, currentMeanShape


def procrustesAlign(mean, allLandmarkSets):
  mean = scaleShape(mean)
  i,j,k=allLandmarkSets.shape
  for index in range(k):
    allLandmarkSets[:,:,index] = alignShape(mean, allLandmarkSets[:,:,index])
  return allLandmarkSets

def applyCenterScale(landmarkSet):
  landmarkSet=centerShape(landmarkSet)
  landmarkSet=scaleShape(landmarkSet)
  return landmarkSet

def runGPANoScale(allLandmarkSets, semiLandmarkIndices=None, slidingMethod='BE', curves=None):
    if semiLandmarkIndices is None:
      semiLandmarkIndices = []
    if semiLandmarkIndices:
      # Sliding semilandmarks are defined on centroid-size-scaled configurations
      # (geomorph gpagen), so the Boas / no-scale path defers to the standard
      # scaled sliding GPA when sliders are present.
      return runGPAWithSliders(allLandmarkSets, surfaceIndices=semiLandmarkIndices,
                               curves=curves, slidingMethod=slidingMethod)
    i,j,k = allLandmarkSets.shape
    for index in range(k):
      landmarkSet = allLandmarkSets[:,:,index]
      tempSet = applyCenter(landmarkSet)  # center only, no scaling
      allLandmarkSets[:,:,index] = tempSet
    allLandmarkSets = procrustesAlignNoScale(allLandmarkSets[:,:,0], allLandmarkSets)
    initialMeanShape = meanShape(allLandmarkSets)
    initialMeanShape = centerShape(initialMeanShape) # re-center when no scaling
    diff = 1
    tries = 0
    while diff > 0.0001 and tries < 5:
      allLandmarkSets = procrustesAlignNoScale(initialMeanShape, allLandmarkSets)
      currentMeanShape = meanShape(allLandmarkSets)
      currentMeanShape = centerShape(currentMeanShape)  # re-center when no scaling
      diff = np.linalg.norm(initialMeanShape-currentMeanShape)
      initialMeanShape = currentMeanShape
      tries += 1
    for index in range(k):
      allLandmarkSets[:,:,index] = centerShape(allLandmarkSets[:,:,index])
    return allLandmarkSets, currentMeanShape

def procrustesAlignNoScale(mean, allLandmarkSets):
    i,j,k = allLandmarkSets.shape
    mean = centerShape(mean)  # re-center when no scaling
    for index in range(k):
      aligned = alignShape(mean, allLandmarkSets[:, :, index])
      aligned = centerShape(aligned)  # re-center when no scaling
      allLandmarkSets[:,:,index] = aligned
    return allLandmarkSets

def applyCenter(landmarkSet):
  landmarkSet=centerShape(landmarkSet)
  return landmarkSet
