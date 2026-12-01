import os
import unittest
import vtk, qt, ctk, slicer
from slicer.ScriptedLoadableModule import *
import logging
import fnmatch
import  numpy as np
import random
import math

import re
import csv
#
# PseudoLMGenerator
#

class PseudoLMGenerator(ScriptedLoadableModule):
  """Uses ScriptedLoadableModule base class, available at:
    https://github.com/Slicer/Slicer/blob/master/Base/Python/slicer/ScriptedLoadableModule.py
    """

  def __init__(self, parent):
    ScriptedLoadableModule.__init__(self, parent)
    self.parent.title = "PseudoLMGenerator" # TODO make this more human readable by adding spaces
    self.parent.categories = ["SlicerMorph.Geometric Morphometrics"]
    self.parent.dependencies = []
    self.parent.contributors = ["Sara Rolfe (UW), Murat Maga (UW)"] # replace with "Firstname Lastname (Organization)"
    self.parent.helpText = """
      This module densely samples pseudo-landmarks on the surface of a model.
      <p>For more information see the <a href="https://github.com/SlicerMorph/SlicerMorph/tree/master/Docs/PseudoLMGenerator">online documentation.</a>.</p>
      """
    #self.parent.helpText += self.getDefaultModuleDocumentationLink()
    self.parent.acknowledgementText = """
      This module was developed by Sara Rolfe and Murat Maga for SlicerMorph. Development of SlicerMorph is supported by NSF grants 1759883 and 2301405 to Murat Maga.
      """ # replace with organization, grant and thanks.

    # Additional initialization step after application startup is complete
    #slicer.app.connect("startupCompleted()", registerSampleData)


#
# Register sample data sets in Sample Data module
#


#
# PseudoLMGeneratorWidget
#

class PseudoLMGeneratorWidget(ScriptedLoadableModuleWidget):
  """Uses ScriptedLoadableModuleWidget base class, available at:
    https://github.com/Slicer/Slicer/blob/master/Base/Python/slicer/ScriptedLoadableModule.py
    """
  def onSelect(self):
    self.getPointNumberButton.enabled = bool ( self.modelSelector.currentNode() )
    # release the cached visibility of a previously selected model
    currentNode = self.modelSelector.currentNode()
    if self.surfaceVisibilityKey is not None and (currentNode is None or currentNode.GetID() != self.surfaceVisibilityKey[0]):
      self.surfaceVisibility = None
      self.surfaceVisibilityKey = None
    self.onToggleModel()

  def setup(self):
    ScriptedLoadableModuleWidget.setup(self)

    # Instantiate and connect widgets ...
    #
    # Parameters Area
    #
    parametersCollapsibleButton = ctk.ctkCollapsibleButton()
    parametersCollapsibleButton.text = "Input Parameters"
    self.layout.addWidget(parametersCollapsibleButton)

    # Layout within the dummy collapsible button
    parametersFormLayout = qt.QFormLayout(parametersCollapsibleButton)

    #
    # Select base model
    #
    self.modelSelector = slicer.qMRMLNodeComboBox()
    self.modelSelector.nodeTypes = ( ("vtkMRMLModelNode"), "" )
    self.modelSelector.selectNodeUponCreation = False
    self.modelSelector.addEnabled = False
    self.modelSelector.removeEnabled = False
    self.modelSelector.noneEnabled = True
    self.modelSelector.showHidden = False
    self.modelSelector.setMRMLScene( slicer.mrmlScene )
    parametersFormLayout.addRow("Base model: ", self.modelSelector)

    #
    # Set spacing tolerance
    #
    self.spacingTolerance = ctk.ctkSliderWidget()
    self.spacingTolerance.singleStep = .1
    self.spacingTolerance.minimum = 0
    self.spacingTolerance.maximum = 10
    self.spacingTolerance.value = 4
    self.spacingTolerance.setToolTip("Set tolerance of spacing as a percentage of the image diagonal")
    parametersFormLayout.addRow("Spacing tolerance: ", self.spacingTolerance)

    #
    # Parameters Area
    #
    templateCollapsibleButton = ctk.ctkCollapsibleButton()
    templateCollapsibleButton.text = "Template Geometry"
    self.layout.addWidget(templateCollapsibleButton)

    # Layout within the dummy collapsible button
    templateFormLayout = qt.QFormLayout(templateCollapsibleButton)

    #
    # Select geometry of template
    #
    self.OriginalType=qt.QRadioButton()
    self.OriginalType.setChecked(True)
    self.EllipseType=qt.QRadioButton()
    self.SphereType=qt.QRadioButton()
    self.ExternalShellType=qt.QRadioButton()
    self.ExternalShellType.setToolTip("Place evenly spaced points on the external surface only, with no two points closer than the spacing tolerance. "
                                      "Internal surfaces are excluded automatically, and no projection step is needed.")
    templateFormLayout.addRow("Original Geometry", self.OriginalType)
    templateFormLayout.addRow("Ellipse", self.EllipseType)
    templateFormLayout.addRow("Sphere", self.SphereType)
    templateFormLayout.addRow("External shell (Poisson-disk)", self.ExternalShellType)
    if not (hasattr(vtk, 'vtkPoissonDiskSampler') and hasattr(vtk, 'vtkHardwareSelector')):
      self.ExternalShellType.enabled = False
      self.ExternalShellType.setToolTip("Not available: this version of Slicer lacks vtkPoissonDiskSampler. Use a newer Slicer.")

    #
    # Symmetrize the template
    #
    self.symmetrizeCheckBox = qt.QCheckBox()
    self.symmetrizeCheckBox.checked = False
    self.symmetrizeCheckBox.setToolTip("If checked, the mid-sagittal plane is estimated automatically from the model and the template is made bilaterally symmetric, output as matched normal / inverse / midline landmark sets. Leave unchecked for structures that are not bilaterally symmetric.")
    templateFormLayout.addRow("Symmetrize the template", self.symmetrizeCheckBox)

    #
    # Set template scale factor
    #
    self.scaleFactor = ctk.ctkSliderWidget()
    self.scaleFactor.enabled = False
    self.scaleFactor.singleStep = 1
    self.scaleFactor.minimum = 75
    self.scaleFactor.maximum = 150
    self.scaleFactor.value = 110
    self.scaleFactor.setToolTip("Set  template scale factor as a percentage of the image diagonal")
    templateFormLayout.addRow("Template scale factor : ", self.scaleFactor)

    #
    # Set max projection factor
    #
    self.projectionFactor = ctk.ctkSliderWidget()
    self.projectionFactor.enabled = False
    self.projectionFactor.singleStep = 1
    self.projectionFactor.minimum = 1
    self.projectionFactor.maximum = 200
    self.projectionFactor.value = 10
    self.projectionFactor.setToolTip("Set maximum projection as a percentage of the image diagonal")
    templateFormLayout.addRow("Maximum projection factor : ", self.projectionFactor)

    #
    # Set minimum openness (external shell only)
    #
    self.minimumOpenness = ctk.ctkSliderWidget()
    self.minimumOpenness.enabled = False
    self.minimumOpenness.singleStep = 1
    self.minimumOpenness.minimum = 0
    self.minimumOpenness.maximum = 30
    self.minimumOpenness.value = 8
    self.minimumOpenness.setToolTip("External shell only: keep surface that can be seen from at least this percentage of directions around the model. "
                                    "Higher values drop surfaces seen only deep through openings, such as the inside of foramina or the endocranium through the foramen magnum. "
                                    "0 keeps every surface that can be seen from outside.")
    templateFormLayout.addRow("Minimum openness (%) : ", self.minimumOpenness)

    #
    # Run Area
    #
    samplingCollapsibleButton = ctk.ctkCollapsibleButton()
    samplingCollapsibleButton.text = "Run Sampling"
    self.layout.addWidget(samplingCollapsibleButton)

    # Layout within the dummy collapsible button
    samplingFormLayout = qt.QFormLayout(samplingCollapsibleButton)
    #
    # Get Subsample Rate Button
    #
    self.getPointNumberButton = qt.QPushButton("Get subsample number")
    self.getPointNumberButton.toolTip = "Output the number of points sampled on the template shape."
    self.getPointNumberButton.enabled = False
    samplingFormLayout.addRow(self.getPointNumberButton)

    #
    # Subsample Information
    #
    self.subsampleInfo = qt.QPlainTextEdit()
    self.subsampleInfo.setPlaceholderText("Subsampling information")
    self.subsampleInfo.setReadOnly(True)
    samplingFormLayout.addRow(self.subsampleInfo)

    #
    # Apply sphere button
    #
    self.applySphereButton = qt.QPushButton("Generate template")
    self.applySphereButton.toolTip = "Generate sampled template shape."
    self.applySphereButton.enabled = False
    samplingFormLayout.addRow(self.applySphereButton)

    #
    # Project Points button
    #
    self.projectPointsButton = qt.QPushButton("Project points to surface")
    self.projectPointsButton.toolTip = "Project the points from the sampled template to the model surface."
    self.projectPointsButton.enabled = False
    samplingFormLayout.addRow(self.projectPointsButton)

    #
    # Clean Points button
    #
    self.cleanButton = qt.QPushButton("Enforce spatial sampling rate")
    self.cleanButton.toolTip = "Remove points spaced closer than the user-specified tolerance."
    self.cleanButton.enabled = False
    samplingFormLayout.addRow(self.cleanButton)



    # the surface visibility is slow to compute and independent of the spacing
    # and minimum openness, so it is kept for reuse while those are tuned
    self.surfaceVisibility = None
    self.surfaceVisibilityKey = None

    # connections
    self.modelSelector.connect('currentNodeChanged(vtkMRMLNode*)', self.onSelect)
    for templateTypeButton in [self.OriginalType, self.EllipseType, self.SphereType, self.ExternalShellType]:
      templateTypeButton.connect('toggled(bool)', self.onToggleModel)
    for shellParameter in [self.spacingTolerance, self.minimumOpenness]:
      shellParameter.connect('valueChanged(double)', self.onShellParameterChanged)
    self.getPointNumberButton.connect('clicked(bool)', self.onGetPointNumberButton)
    self.applySphereButton.connect('clicked(bool)', self.onApplySphereButton)
    self.projectPointsButton.connect('clicked(bool)', self.onProjectPointsButton)
    self.cleanButton.connect('clicked(bool)', self.onCleanButton)

    # Add vertical spacer
    self.layout.addStretch(1)

  def cleanup(self):
    pass

  def onToggleModel(self):
    isExternalShell = self.ExternalShellType.isChecked()
    self.scaleFactor.enabled = not (self.OriginalType.isChecked() or isExternalShell)
    # the external shell places points directly on the surface; nothing is projected
    self.projectionFactor.enabled = bool(self.modelSelector.currentNode()) and not isExternalShell
    self.minimumOpenness.enabled = isExternalShell
    # a template made for another model or geometry option cannot be carried
    # into the later steps, so the workflow restarts at "Get subsample number"
    self.applySphereButton.enabled = False
    self.projectPointsButton.enabled = False
    self.cleanButton.enabled = False

  def onShellParameterChanged(self):
    # In external shell mode the points are made at "Get subsample number" with
    # the spacing and openness at that time; after a change, require a rerun so
    # stale points cannot be turned into landmarks.
    if self.ExternalShellType.isChecked():
      self.applySphereButton.enabled = False
      self.cleanButton.enabled = False

  def getSurfaceVisibility(self, modelNode):
    # Compute the surface visibility of the model, or reuse the one computed for
    # the same, unmodified model. The key holds the polydata object itself (not
    # its id), so a replaced polydata can never match a stale entry.
    polyData = modelNode.GetPolyData()
    key = (modelNode.GetID(), polyData, polyData.GetMTime() if polyData else None)
    if self.surfaceVisibility is not None and self.surfaceVisibilityKey[0] == key[0] \
        and self.surfaceVisibilityKey[1] is key[1] and self.surfaceVisibilityKey[2] == key[2]:
      return self.surfaceVisibility
    progressDialog = slicer.util.createProgressDialog(labelText="Finding the external surface of the model...", windowTitle="External shell", maximum=100)
    def updateProgress(done, total):
      progressDialog.setValue(int(100 * done / total))
      slicer.app.processEvents()
      if progressDialog.wasCanceled:
        raise RuntimeError("Finding the external surface was cancelled.")
    try:
      visibility = PseudoLMGeneratorLogic().computeSurfaceVisibility(modelNode, progressCallback=updateProgress)
    finally:
      progressDialog.close()
    self.surfaceVisibility = visibility
    self.surfaceVisibilityKey = key
    return visibility

  def onGetPointNumberButton(self):
    logic = PseudoLMGeneratorLogic()
    spacingPercentage = self.spacingTolerance.value/100
    scaleFactor = self.scaleFactor.value/100
    if self.EllipseType.isChecked():
      template = logic.generateEllipseTemplate(self.modelSelector.currentNode(), spacingPercentage, scaleFactor)
    elif self.SphereType.isChecked():
      template = logic.generateSphereTemplate(self.modelSelector.currentNode(), spacingPercentage, scaleFactor)
    elif self.ExternalShellType.isChecked():
      try:
        visibility = self.getSurfaceVisibility(self.modelSelector.currentNode())
        shell = logic.extractExternalShell(visibility, self.minimumOpenness.value/100)
        self.externalShellPoints = logic.sampleExternalShell(shell, spacingPercentage)
      except Exception as e:
        slicer.util.errorDisplay(f"Could not sample the external shell: {e}")
        return
      self.templatePolyData = shell['polyData']
      self.subsampleInfo.insertPlainText(f'The external shell ({100 * shell["externalAreaFraction"]:.0f}% of the surface area) holds {len(self.externalShellPoints)} evenly spaced points. This is the final number of semi-landmarks. \n')
      self.applySphereButton.enabled = True
      return
    else:
      template = logic.generateOriginalGeometryTemplate(self.modelSelector.currentNode(), spacingPercentage)

    self.templatePolyData = template

    self.subsampleInfo.insertPlainText(f'The subsampled template has a total of {self.templatePolyData.GetNumberOfPoints()} points. \n')

    # enable next step
    self.applySphereButton.enabled = True

  def onApplySphereButton(self):
    logic = PseudoLMGeneratorLogic()
    if self.ExternalShellType.isChecked():
      # show the external shell itself so it can be checked before placing points
      shellCopy = vtk.vtkPolyData()
      shellCopy.DeepCopy(self.templatePolyData)
      self.templateNode = logic.addTemplateToScene(shellCopy)
      self.templateNode.SetName(slicer.mrmlScene.GenerateUniqueName("externalShell"))
      self.templateNode.GetDisplayNode().SetRepresentation(slicer.vtkMRMLDisplayNode.SurfaceRepresentation)
      # the points already lie on the surface: skip the projection step
      self.cleanButton.enabled = True
      return

    # set up MRML node for sphere polyData and visualize
    self.templateNode = logic.addTemplateToScene(self.templatePolyData)

    # enable next step
    self.projectPointsButton.enabled = True

  def onProjectPointsButton(self):
    logic = PseudoLMGeneratorLogic()
    isOriginalGeometry = self.OriginalType.isChecked()
    maxProjection = self.projectionFactor.value/100
    projectionModel = self.modelSelector.currentNode().GetPolyData()
    if isOriginalGeometry:
      projectionTemplate = projectionModel
    else:
      projectionTemplate = self.templateNode.GetPolyData()

    self.projectedLM = logic.runPointProjection(projectionTemplate, projectionModel, self.templateNode.GetPolyData().GetPoints(), maxProjection, isOriginalGeometry)

    # update visualization
    self.templateNode.SetDisplayVisibility(False)
    self.projectedLM.SetDisplayVisibility(True)
    self.projectedLM.GetDisplayNode().SetPointLabelsVisibility(False)
    red=[1,0,0]
    self.projectedLM.GetDisplayNode().SetSelectedColor(red)

    # enable next step
    self.cleanButton.enabled = True

  def onCleanButton(self):
    logic = PseudoLMGeneratorLogic()
    spacingPercentage = self.spacingTolerance.value/100
    if self.ExternalShellType.isChecked():
      # the Poisson-disk points already satisfy the spacing; no filtering needed
      self.sphericalSemiLandmarks = logic.addLandmarksFromArray(self.externalShellPoints)
      self.templateNode.SetDisplayVisibility(False)
    else:
      self.sphericalSemiLandmarks = logic.runCleaningFast(self.projectedLM, self.templateNode, spacingPercentage)
      self.projectedLM.SetDisplayVisibility(False)

    # update visualization
    for i in range(self.sphericalSemiLandmarks.GetNumberOfControlPoints()):
      self.sphericalSemiLandmarks.SetNthControlPointLocked(i,True)

    self.sphericalSemiLandmarks.GetDisplayNode().SetPointLabelsVisibility(False)
    green=[0,1,0]
    purple=[1,0,1]
    self.sphericalSemiLandmarks.GetDisplayNode().SetSelectedColor(green)
    self.sphericalSemiLandmarks.GetDisplayNode().SetColor(purple)

    #confirm number of cleaned points is in the expected range
    self.subsampleInfo.insertPlainText(f'After filtering there are {self.sphericalSemiLandmarks.GetNumberOfControlPoints()} semi-landmark points. \n')

    if self.symmetrizeCheckBox.checked:
      planeNode = logic.detectSymmetryPlane(self.modelSelector.currentNode())
      normalNode, inverseNode, midlineNode, symmetricNode = logic.symmetrizeTemplate(self.modelSelector.currentNode(), self.sphericalSemiLandmarks, planeNode, spacingPercentage)
      self.sphericalSemiLandmarks.SetDisplayVisibility(False)
      # group the matched sides + midline in a folder named after the joint landmark set
      folderName = symmetricNode.GetName().replace("SymmetricPseudoLandmarks", "SymmetricPseudoLMs")
      self.nestNodesInFolder([normalNode, inverseNode, midlineNode], folderName)
      # show only the combined symmetric landmark set by default; hide the rest
      for node in [self.templateNode, normalNode, inverseNode, midlineNode]:
        node.SetDisplayVisibility(False)
      symmetricNode.SetDisplayVisibility(True)
      slicer.mrmlScene.RemoveNode(planeNode)  # transient: only used to define the reflection
      self.subsampleInfo.insertPlainText(f'Symmetrized about the auto-detected plane: {normalNode.GetNumberOfControlPoints()} normal + {inverseNode.GetNumberOfControlPoints()} inverse (matched pairs) + {midlineNode.GetNumberOfControlPoints()} midline points. \n')

  def nestNodesInFolder(self, nodes, folderName):
    # Group the given nodes under a new subject-hierarchy folder. folderName is
    # expected to be unique (the combined node's name), so repeated runs get
    # their own distinct folder. Per-node visibility is set by the caller; the
    # folder's own visibility is left on so the shown node stays visible.
    shNode = slicer.mrmlScene.GetSubjectHierarchyNode()
    folderItemID = shNode.CreateFolderItem(shNode.GetSceneItemID(), folderName)
    for node in nodes:
      shNode.SetItemParent(shNode.GetItemByDataNode(node), folderItemID)
    return folderItemID
#
# PseudoLMGeneratorLogic
#

class PseudoLMGeneratorLogic(ScriptedLoadableModuleLogic):
  """This class should implement all the actual
    computation done by your module.  The interface
    should be such that other python code can import
    this class and make use of the functionality without
    requiring an instance of the Widget.
    Uses ScriptedLoadableModuleLogic base class, available at:
    https://github.com/Slicer/Slicer/blob/master/Base/Python/slicer/ScriptedLoadableModule.py
    """
  def setAllLandmarksType(self,landmarkNode, setToSemiType):
    landmarkDescription = "Semi"
    if setToSemiType is False:
      landmarkDescription = "Fixed"
    for controlPointIndex in range(landmarkNode.GetNumberOfControlPoints()):
      landmarkNode.SetNthControlPointDescription(controlPointIndex, landmarkDescription)

  def _pointsToPolyData(self, points):
    # Wrap an Nx3 numpy array as a vtkPolyData vertex cloud (for ICP / locators).
    from vtk.util import numpy_support
    polyData = vtk.vtkPolyData()
    vtkPoints = vtk.vtkPoints()
    vtkPoints.SetData(numpy_support.numpy_to_vtk(np.ascontiguousarray(points, dtype=np.float64)))
    polyData.SetPoints(vtkPoints)
    vertexFilter = vtk.vtkVertexGlyphFilter()
    vertexFilter.SetInputData(polyData)
    vertexFilter.Update()
    return vertexFilter.GetOutput()

  def detectSymmetryPlane(self, modelNode, sampleSize=40000):
    # Estimate the bilateral (mid-sagittal) symmetry plane automatically, with no
    # manually drawn plane and no assumption about surface orientation. The model
    # is reflected across an initial guess plane and the reflection is rigidly
    # registered back onto the original (reflective ICP); the composed improper
    # transform is the mirror operator, whose eigenvector for eigenvalue -1 is the
    # plane normal. Returns a vtkMRMLMarkupsPlaneNode.
    points = slicer.util.arrayFromModelPoints(modelNode).astype(float)
    points = points[np.isfinite(points).all(axis=1)]
    center = points.mean(axis=0)
    if len(points) > sampleSize:
      generator = np.random.default_rng(0)
      points = points[generator.choice(len(points), sampleSize, replace=False)]

    # Initial guess: reflect across the plane normal to the shortest bounding-box axis.
    extent = points.max(axis=0) - points.min(axis=0)
    guessNormal = np.zeros(3)
    guessNormal[int(np.argmin(extent))] = 1.0
    reflectionMatrix = np.eye(4)
    reflectionMatrix[:3, :3] = np.eye(3) - 2.0 * np.outer(guessNormal, guessNormal)
    reflectionMatrix[:3, 3] = 2.0 * float(center @ guessNormal) * guessNormal
    reflected = (reflectionMatrix[:3, :3] @ points.T).T + reflectionMatrix[:3, 3]

    # Rigid ICP: reflected cloud -> original cloud.
    icp = vtk.vtkIterativeClosestPointTransform()
    icp.SetSource(self._pointsToPolyData(reflected))
    icp.SetTarget(self._pointsToPolyData(points))
    icp.GetLandmarkTransform().SetModeToRigidBody()
    icp.SetMaximumNumberOfIterations(60)
    icp.Update()
    icpMatrix = np.array([[icp.GetMatrix().GetElement(i, j) for j in range(4)] for i in range(4)])

    mirror = icpMatrix @ reflectionMatrix
    eigenvalues, eigenvectors = np.linalg.eig(mirror[:3, :3])
    normal = np.real(eigenvectors[:, int(np.argmin(eigenvalues.real))])
    normal = normal / np.linalg.norm(normal)
    offset = float(normal @ mirror[:3, 3]) / 2.0
    origin = center - (float(center @ normal) - offset) * normal

    tilt = np.degrees(np.arccos(min(1.0, abs(float(normal @ guessNormal)))))
    logging.info("PseudoLMGenerator: auto symmetry plane tilt %.2f deg from initial axis" % tilt)

    planeNode = slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsPlaneNode', slicer.mrmlScene.GenerateUniqueName('SymmetryPlane'))
    planeNode.SetNormalWorld(normal.tolist())
    planeNode.SetOriginWorld(origin.tolist())
    return planeNode

  def symmetrizeTemplate(self, modelNode, landmarkNode, plane, samplingPercentage):
    # Build a bilaterally symmetric template from the generated landmarks and
    # return it as distinct, index-matched markups nodes: the kept ("normal")
    # side, its exact mirror ("inverse", in the same order so index i is the
    # left/right partner across the two nodes), the midline (snapped onto the
    # plane), and a combined node. One side is kept and reflected so the two
    # sides correspond exactly, which is what makes the pairs usable for
    # asymmetry analysis.
    normal = [0.0, 0.0, 0.0]
    origin = [0.0, 0.0, 0.0]
    plane.GetNormalWorld(normal)
    plane.GetOriginWorld(origin)
    normal = np.array(normal, dtype=float)
    normal = normal / np.linalg.norm(normal)
    offset = float(np.array(origin, dtype=float) @ normal)

    points = slicer.util.arrayFromMarkupsControlPoints(landmarkNode, world=True).astype(float)
    signed = points @ normal - offset

    def reflectAcrossPlane(pointArray):
      return pointArray - 2.0 * (pointArray @ normal - offset)[:, None] * normal[None]

    midlineTolerance = 0.5 * samplingPercentage * modelNode.GetPolyData().GetLength()
    isMidline = np.abs(signed) < midlineTolerance

    # Keep whichever side of the plane carries more points as the reference side.
    positiveSide = signed >= midlineTolerance
    negativeSide = signed <= -midlineTolerance
    normalMask = positiveSide if int(np.count_nonzero(positiveSide)) >= int(np.count_nonzero(negativeSide)) else negativeSide

    normalPoints = points[normalMask]
    # inverse is the exact analytic mirror of the kept side and is intentionally
    # NOT re-projected onto the model surface: exact left/right correspondence is
    # required for a symmetric template, and re-projecting would reintroduce
    # asymmetry. On a near-symmetric reference the mirror lands essentially on the
    # surface anyway; on a strongly asymmetric one it may sit slightly off it.
    inversePoints = reflectAcrossPlane(normalPoints)
    midlinePoints = points[isMidline] - signed[isMidline][:, None] * normal[None]
    midlinePoints = self._mergeClosePoints(midlinePoints, midlineTolerance)

    blocks = [normalPoints, inversePoints]
    if len(midlinePoints):
      blocks.append(midlinePoints)
    combinedPoints = np.vstack(blocks)

    normalNode = self._makeLandmarkNode(normalPoints, 'PseudoLandmarks_normal', [0.0, 0.6, 1.0], 'n')
    inverseNode = self._makeLandmarkNode(inversePoints, 'PseudoLandmarks_inverse', [1.0, 0.4, 0.0], 'i')
    midlineNode = self._makeLandmarkNode(midlinePoints, 'PseudoLandmarks_midline', [0.0, 1.0, 0.0], 'm')
    combinedNode = self._makeLandmarkNode(combinedPoints, 'SymmetricPseudoLandmarks', [1.0, 0.0, 1.0], None)
    return normalNode, inverseNode, midlineNode, combinedNode

  def _makeLandmarkNode(self, pointsArray, name, color, labelPrefix):
    # Create a semi-landmark markups node from an Nx3 world-coordinate array.
    node = slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsFiducialNode', slicer.mrmlScene.GenerateUniqueName(name))
    node.CreateDefaultDisplayNodes()
    if len(pointsArray):
      slicer.util.updateMarkupsControlPointsFromArray(node, np.ascontiguousarray(pointsArray, dtype=np.float64), world=True)
    self.setAllLandmarksType(node, True)
    if labelPrefix is not None:
      for controlPointIndex in range(node.GetNumberOfControlPoints()):
        node.SetNthControlPointLabel(controlPointIndex, "%s_%d" % (labelPrefix, controlPointIndex))
    node.GetDisplayNode().SetPointLabelsVisibility(False)
    node.GetDisplayNode().SetSelectedColor(color)
    return node

  def _mergeClosePoints(self, pointsArray, tolerance):
    # Merge points closer than tolerance, used to collapse near-duplicate midline
    # points that straddle the plane. Returns the deduplicated Nx3 array.
    if len(pointsArray) == 0:
      return pointsArray
    from vtk.util import numpy_support
    cleaner = vtk.vtkCleanPolyData()
    cleaner.SetInputData(self._pointsToPolyData(pointsArray))
    cleaner.SetToleranceIsAbsolute(True)
    cleaner.SetAbsoluteTolerance(tolerance)
    cleaner.Update()
    mergedPoints = cleaner.GetOutput().GetPoints()
    if mergedPoints is None or mergedPoints.GetNumberOfPoints() == 0:
      return pointsArray
    return numpy_support.vtk_to_numpy(mergedPoints.GetData()).astype(float)

  def runCleaningPointCloud(self, projectedLM, sphere, spacingPercentage):
    # Convert projected surface points to a VTK array for transform
    targetPoints = vtk.vtkPoints()
    for i in range(projectedLM.GetNumberOfControlPoints()):
      p = projectedLM.GetNthControlPointPosition(i)
      targetPoints.InsertNextPoint(p)
      print("inserting vtk point: ", p)

    pointPD=vtk.vtkPolyData()
    pointPD.SetPoints(targetPoints)

    glyphFilter=vtk.vtkGlyph3D()
    glyphFilter.SetInputData(pointPD)
    glyphFilter.Update()
    glyphPD = glyphFilter.GetOutput()

    cleanFilter=vtk.vtkCleanPolyData()
    cleanFilter.SetTolerance(spacingPercentage)
    cleanFilter.SetInputData(glyphPD)
    cleanFilter.Update()
    outputPoints = cleanFilter.GetOutput()

    sphereSampleLMNode= slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsFiducialNode',slicer.mrmlScene.GenerateUniqueName("PseudoLandmarks"))
    sphereSampleLMNode.CreateDefaultDisplayNodes()
    for i in range(outputPoints.GetNumberOfPoints()):
      point = outputPoints.GetPoint(i)
      sphereSampleLMNode.AddControlPoint(point)
      print("inserting fiducial point: ", p)

    landmarkTypeSemi=True
    self.setAllLandmarksType(sphereSampleLMNode, landmarkTypeSemi)
    return sphereSampleLMNode

  def runCleaningFast(self, projectedLM, sphere, spacingPercentage):
    # Convert projected surface points to a VTK array for transform
    targetPoints = vtk.vtkPoints()
    for i in range(projectedLM.GetNumberOfControlPoints()):
      p = projectedLM.GetNthControlPointPosition(i)
      targetPoints.InsertNextPoint(p)

    templateData = sphere.GetPolyData()
    templateData.SetPoints(targetPoints)

    # Clean up semi-landmarks within radius
    filter=vtk.vtkCleanPolyData()
    filter.SetToleranceIsAbsolute(False)
    filter.SetTolerance(spacingPercentage/2)
    filter.SetInputData(templateData)
    filter.Update()
    cleanPolyData=filter.GetOutput()

    # Create a landmark node from the cleaned polyData
    sphereSampleLMNode= slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsFiducialNode',slicer.mrmlScene.GenerateUniqueName("PseudoLandmarks"))
    sphereSampleLMNode.CreateDefaultDisplayNodes()
    for i in range(cleanPolyData.GetNumberOfPoints()):
      point = cleanPolyData.GetPoint(i)
      sphereSampleLMNode.AddControlPoint(point)

    landmarkTypeSemi=True
    self.setAllLandmarksType(sphereSampleLMNode, landmarkTypeSemi)
    return sphereSampleLMNode

  def runCleaning(self, projectedLM, sphere, spacingPercentage):
    # Convert projected surface points to a VTK array for transform
    targetPoints = vtk.vtkPoints()
    for i in range(projectedLM.GetNumberOfControlPoints()):
      p = projectedLM.GetNthControlPointPosition(i)
      targetPoints.InsertNextPoint(p)

    # Set up a transform between the sphere and the points projected to the surface
    transform = vtk.vtkThinPlateSplineTransform()
    transform.SetSourceLandmarks( sphere.GetPolyData().GetPoints() )
    transform.SetTargetLandmarks( targetPoints )
    transform.SetBasisToR()

    # Apply the transform to the sphere to create a model with spherical topology
    transformNode=slicer.mrmlScene.AddNewNodeByClass("vtkMRMLTransformNode","TPS")
    transformNode.SetAndObserveTransformToParent(transform)
    sphere.SetAndObserveTransformNodeID(transformNode.GetID())
    slicer.vtkSlicerTransformLogic().hardenTransform(sphere)
    sphere.SetDisplayVisibility(False)

    # Clean up semi-landmarks within radius
    filter=vtk.vtkCleanPolyData()
    filter.SetToleranceIsAbsolute(False)
    filter.SetTolerance(spacingPercentage/2)
    filter.SetInputData(sphere.GetPolyData())
    filter.Update()
    cleanPolyData=filter.GetOutput()

    # Create a landmark node from the cleaned polyData
    sphereSampleLMNode= slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsFiducialNode',slicer.mrmlScene.GenerateUniqueName("PseudoLandmarks"))
    sphereSampleLMNode.CreateDefaultDisplayNodes()
    for i in range(cleanPolyData.GetNumberOfPoints()):
      point = cleanPolyData.GetPoint(i)
      sphereSampleLMNode.AddControlPoint(point)

    landmarkTypeSemi=True
    self.setAllLandmarksType(sphereSampleLMNode, landmarkTypeSemi)
    return sphereSampleLMNode

  def runPointProjection(self, sphere, model, spherePoints, maxProjectionFactor, isOriginalGeometry):
    maxProjection = (model.GetLength()) * maxProjectionFactor
    print('max projection: ', maxProjection)
    # project landmarks from template to model
    projectedPoints = self.projectPointsPolydata(sphere, model, spherePoints, maxProjection)
    projectedLMNode= slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsFiducialNode',slicer.mrmlScene.GenerateUniqueName("projectedLM"))
    projectedLMNode.CreateDefaultDisplayNodes()
    if(isOriginalGeometry):
      for i in range(projectedPoints.GetNumberOfPoints()):
        point = projectedPoints.GetPoint(i)
        projectedLMNode.AddControlPoint(point)
      return projectedLMNode
    else:
      #project landmarks from model to model external surface
      projectedPointsExternal = self.projectPointsPolydata(model, model, projectedPoints, maxProjection)
      for i in range(projectedPointsExternal.GetNumberOfPoints()):
        point = projectedPointsExternal.GetPoint(i)
        projectedLMNode.AddControlPoint(point)
      return projectedLMNode

  def projectPointsPolydata(self, sourcePolydata, targetPolydata, originalPoints, rayLength):
    #set up polydata for projected points to return
    projectedPointData = vtk.vtkPolyData()
    projectedPoints = vtk.vtkPoints()
    projectedPointData.SetPoints(projectedPoints)

    #set up locater for intersection with normal vector rays
    obbTree = vtk.vtkOBBTree()
    obbTree.SetDataSet(targetPolydata)
    obbTree.BuildLocator()

    #set up point locator for finding surface normals and closest point
    pointLocator = vtk.vtkPointLocator()
    pointLocator.SetDataSet(sourcePolydata)
    pointLocator.BuildLocator()

    targetPointLocator = vtk.vtkPointLocator()
    targetPointLocator.SetDataSet(targetPolydata)
    targetPointLocator.BuildLocator()

    #get surface normal from each landmark point
    rayDirection=[0,0,0]
    normalArray = sourcePolydata.GetPointData().GetArray("Normals")
    if(not normalArray):
      print("no normal array, calculating....")
      normalFilter=vtk.vtkPolyDataNormals()
      normalFilter.ComputePointNormalsOn()
      normalFilter.SetInputData(sourcePolydata)
      normalFilter.Update()
      normalArray = normalFilter.GetOutput().GetPointData().GetArray("Normals")
      if(not normalArray):
        print("Error: no normal array")
        return projectedPointData
    print('Original points:', originalPoints.GetNumberOfPoints() )
    for index in range(originalPoints.GetNumberOfPoints()):
      originalPoint= originalPoints.GetPoint(index)
      # get ray direction from closest normal
      closestPointId = pointLocator.FindClosestPoint(originalPoint)
      rayDirection = normalArray.GetTuple(closestPointId)
      rayEndPoint=[0,0,0]
      for dim in range(len(rayEndPoint)):
        rayEndPoint[dim] = originalPoint[dim] + rayDirection[dim]* rayLength
      intersectionIds=vtk.vtkIdList()
      intersectionPoints=vtk.vtkPoints()
      obbTree.IntersectWithLine(originalPoint,rayEndPoint,intersectionPoints,intersectionIds)
      #if there are intersections, update the point to most external one.
      if intersectionPoints.GetNumberOfPoints() > 0:
        exteriorPoint = intersectionPoints.GetPoint(intersectionPoints.GetNumberOfPoints()-1)
        projectedPoints.InsertNextPoint(exteriorPoint)
      #if there are no intersections, reverse the normal vector
      else:
        for dim in range(len(rayEndPoint)):
          rayEndPoint[dim] = originalPoint[dim] + rayDirection[dim]* -rayLength
        obbTree.IntersectWithLine(originalPoint,rayEndPoint,intersectionPoints,intersectionIds)
        if intersectionPoints.GetNumberOfPoints()>0:
          exteriorPoint = intersectionPoints.GetPoint(0)
          projectedPoints.InsertNextPoint(exteriorPoint)
        #if none in reverse direction, use closest model point
        else:
          closestPointId = targetPointLocator.FindClosestPoint(originalPoint)
          rayOrigin = targetPolydata.GetPoint(closestPointId)
          projectedPoints.InsertNextPoint(rayOrigin)
    print('Projected points:', originalPoints.GetNumberOfPoints() )
    return projectedPointData

  def getTemplateLandmarks(self, spherePolyData):
    semiLMNode= slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsFiducialNode',slicer.mrmlScene.GenerateUniqueName("templatePoints"))
    semiLMNode.CreateDefaultDisplayNodes()
    for i in range(spherePolyData.GetNumberOfPoints()):
      point = spherePolyData.GetPoint(i)
      semiLMNode.AddControlPoint(point)

    return semiLMNode

  def addTemplateToScene(self, spherePolyData):
    sphereNode= slicer.mrmlScene.AddNewNodeByClass('vtkMRMLModelNode',slicer.mrmlScene.GenerateUniqueName("templateModel"))
    sphereNode.CreateDefaultDisplayNodes()
    sphereNode.SetAndObservePolyData(spherePolyData)
    sphereNode.CreateDefaultDisplayNodes()
    sphereNode.GetDisplayNode().SetRepresentation(1)
    sphereNode.GetDisplayNode().SetColor(0,0,1)
    return sphereNode

  #
  # External shell (Poisson-disk) template
  #
  # Two stages, using only VTK and scipy from Slicer's bundled stack:
  #  1. The external shell is the set of triangles that can be seen from
  #     outside. The mesh is rendered off-screen from many directions spread
  #     evenly around it, and vtkHardwareSelector records which triangles cover
  #     at least one pixel in each view. This is an exact depth-buffer test, so
  #     it needs neither a watertight mesh nor consistent normals and works on
  #     raw segmentation output. The fraction of directions a triangle is seen
  #     from is its "openness": open outer surface is seen from a wide range of
  #     directions, while surface glimpsed deep through an opening (inside a
  #     foramen, or the endocranium through the foramen magnum) is seen from
  #     only a few. A minimum openness drops such recesses. On mouse skulls
  #     the internal surfaces fall below about 5% and the outer surface above
  #     about 12%, hence the default of 8%. Openness is
  #     smoothed along the mesh surface only, never through space (see
  #     computeSurfaceVisibility).
  #  2. Points are placed on the external triangles only, by Poisson-disk
  #     sampling (vtkPoissonDiskSampler) of a dense area-uniform sample of them.
  #     Every output point lies exactly on the mesh surface, and no two points
  #     are closer than the requested spacing.
  # The rendering is the slow part and does not depend on the spacing or the
  # minimum openness, so computeSurfaceVisibility is run once per model and its
  # result reused while those are tuned.
  #

  def _triangulate(self, polyData):
    # Triangulated copy of the surface plus its vertices (Nx3), triangles (Mx3)
    # and triangle areas. Triangle i is cell i of the returned polydata.
    from vtk.util import numpy_support
    triangulator = vtk.vtkTriangleFilter()
    triangulator.SetInputData(polyData)
    triangulator.PassVertsOff()
    triangulator.PassLinesOff()
    triangulator.Update()
    surface = triangulator.GetOutput()
    if surface.GetNumberOfPolys() == 0:
      raise ValueError("The model has no surface triangles.")
    vertices = numpy_support.vtk_to_numpy(surface.GetPoints().GetData()).astype(np.float64)
    triangles = numpy_support.vtk_to_numpy(surface.GetPolys().GetConnectivityArray()).astype(np.int64).reshape(-1, 3)
    edge1 = vertices[triangles[:, 1]] - vertices[triangles[:, 0]]
    edge2 = vertices[triangles[:, 2]] - vertices[triangles[:, 0]]
    areas = 0.5 * np.linalg.norm(np.cross(edge1, edge2), axis=1)
    areas[~np.isfinite(areas)] = 0.0
    return surface, vertices, triangles, areas

  def _sampleTriangles(self, vertices, triangles, areas, count, generator):
    # Area-uniform random points on the given triangles. Returns the points and
    # the index of the triangle each point lies on.
    cumulativeArea = np.cumsum(areas)
    triangleIds = np.searchsorted(cumulativeArea, generator.random(count) * cumulativeArea[-1], side='right')
    triangleIds = np.minimum(triangleIds, len(areas) - 1)
    r1 = np.sqrt(generator.random(count))[:, None]
    r2 = generator.random(count)[:, None]
    corners = triangles[triangleIds]
    points = (1.0 - r1) * vertices[corners[:, 0]] + r1 * (1.0 - r2) * vertices[corners[:, 1]] + r1 * r2 * vertices[corners[:, 2]]
    return points, triangleIds

  def _sphereDirections(self, count):
    # Evenly spread unit vectors (Fibonacci sphere).
    indices = np.arange(count) + 0.5
    polar = np.arccos(1.0 - 2.0 * indices / count)
    azimuth = np.pi * (1.0 + 5.0 ** 0.5) * indices
    return np.column_stack([np.cos(azimuth) * np.sin(polar), np.sin(azimuth) * np.sin(polar), np.cos(polar)])

  def _countTriangleViews(self, surface, viewCount, renderSize, progressCallback=None):
    # For each triangle, the number of views in which it covers at least one
    # pixel when the surface is rendered (parallel projection, depth tested)
    # from viewCount directions spread evenly around it.
    from vtk.util import numpy_support
    viewCounts = np.zeros(surface.GetNumberOfCells(), dtype=np.int32)
    bounds = np.array(surface.GetBounds()).reshape(3, 2)
    center = bounds.mean(axis=1)
    radius = 0.5 * np.linalg.norm(bounds[:, 1] - bounds[:, 0])

    renderWindow = vtk.vtkRenderWindow()
    renderWindow.SetOffScreenRendering(1)
    renderWindow.SetSize(renderSize, renderSize)
    renderer = vtk.vtkRenderer()
    renderWindow.AddRenderer(renderer)
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(surface)
    mapper.ScalarVisibilityOff()
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    renderer.AddActor(actor)
    camera = renderer.GetActiveCamera()
    camera.ParallelProjectionOn()
    camera.SetParallelScale(1.02 * radius)
    selector = vtk.vtkHardwareSelector()
    selector.SetRenderer(renderer)
    selector.SetFieldAssociation(vtk.vtkDataObject.FIELD_ASSOCIATION_CELLS)
    # Note: do not call renderWindow.Finalize(); on macOS that leaves Slicer to
    # crash at exit. The window is released normally when it goes out of scope.
    for viewIndex, direction in enumerate(self._sphereDirections(viewCount)):
      viewUp = np.cross(direction, [0.0, 0.0, 1.0])
      if np.linalg.norm(viewUp) < 0.1:
        viewUp = np.cross(direction, [0.0, 1.0, 0.0])
      camera.SetFocalPoint(*center)
      camera.SetPosition(*(center + 3.0 * radius * direction))
      camera.SetViewUp(*viewUp)
      renderer.ResetCameraClippingRange()
      renderWindow.Render()  # the selector needs a rendered frame
      selector.SetArea(0, 0, renderSize - 1, renderSize - 1)
      selection = selector.Select()
      for nodeIndex in range(selection.GetNumberOfNodes()):
        cellIds = selection.GetNode(nodeIndex).GetSelectionList()
        if cellIds is not None and cellIds.GetNumberOfTuples() > 0:
          viewCounts[numpy_support.vtk_to_numpy(cellIds)] += 1
      if progressCallback:
        progressCallback(viewIndex + 1, viewCount)
    pixelSize = 2.0 * 1.02 * radius / renderSize
    return viewCounts, pixelSize

  def computeSurfaceVisibility(self, modelNode, viewCount=162, renderSize=None, smoothingIterations=None, progressCallback=None):
    """Measure how open to the outside each triangle of a model's surface is.

    Returns a dict with the surface vertices, triangles and areas, the openness
    of each triangle (fraction of viewCount directions it is seen from, 0 if it
    cannot be seen from outside) and the model diagonal length. This is the slow
    step; pass the result to extractExternalShell. renderSize (pixels) and
    smoothingIterations are chosen from the triangle size when not given.
    progressCallback(done, total), if given, is called after each rendered view.
    """
    polyData = modelNode.GetPolyData()
    if polyData is None or polyData.GetNumberOfPoints() == 0:
      raise ValueError("The model has no geometry.")
    surface, vertices, triangles, areas = self._triangulate(polyData)
    if not (areas > 0).any():
      raise ValueError("The model has no surface triangles.")

    # A triangle smaller than a pixel wins a pixel in only some of the views it
    # is visible in, which under-counts its openness. The render size is chosen
    # so that a typical triangle is at least two pixels across (within limits).
    edgeLength = np.sqrt(2.31 * np.median(areas[areas > 0]))  # equilateral triangle of median area
    diagonal = surface.GetLength()
    if renderSize is None:
      renderSize = 1024
      if np.isfinite(diagonal) and edgeLength > 0:
        renderSize = int(np.clip(256 * np.ceil(2.0 * 1.02 * diagonal / edgeLength / 256.0), 1024, 2048))
    viewCounts, pixelSize = self._countTriangleViews(surface, viewCount, renderSize, progressCallback)
    if not viewCounts.any():
      raise RuntimeError("Off-screen rendering found no visible surface. 3D rendering (OpenGL) may not be available in this session.")
    viewFraction = viewCounts / float(viewCount)
    finite = np.isfinite(vertices[triangles]).all(axis=(1, 2))
    seen = (viewCounts > 0) & finite & (areas > 0)

    # The remaining pixel noise is averaged out ALONG THE SURFACE: each pass
    # replaces a triangle's value by the area-weighted mean of the seen
    # triangles that share a vertex with it. Averaging through space instead
    # (by distance) must not be used here: across thin bone it mixes the outer
    # surface with the internal surface a fraction of a millimeter behind it,
    # which makes the internal surface look open. Vertices are matched by
    # position so this also works when triangles do not share vertex indices.
    if smoothingIterations is None:
      smoothingIterations = int(np.clip(np.ceil(4.0 * pixelSize / edgeLength), 2, 8)) if edgeLength > 0 else 2
    _, vertexIds = np.unique(np.nan_to_num(vertices), axis=0, return_inverse=True)
    corners = vertexIds.ravel()[triangles]
    vertexCount = int(corners.max()) + 1
    flatCorners = corners.ravel()
    weight = np.where(seen, areas, 0.0)
    value = weight * viewFraction
    for _ in range(smoothingIterations):
      vertexWeight = np.bincount(flatCorners, weights=np.repeat(weight, 3), minlength=vertexCount)
      vertexValue = np.bincount(flatCorners, weights=np.repeat(value, 3), minlength=vertexCount)
      weight = vertexWeight[corners].sum(axis=1)
      value = vertexValue[corners].sum(axis=1)
      scale = weight.max()
      weight /= scale
      value /= scale
    # A visible sliver can be missed in every view, so an unseen triangle that
    # shares a vertex with a seen one takes the smoothed value of its neighbors.
    touchesSeen = (np.bincount(corners[seen].ravel(), minlength=vertexCount) > 0)[corners].any(axis=1)
    valid = (seen | touchesSeen) & finite & (weight > 0)
    openness = np.where(valid, value / np.maximum(weight, 1e-300), 0.0)
    return {
      'vertices': vertices,
      'triangles': triangles,
      'areas': areas,
      'openness': openness,
      'diagonalLength': polyData.GetLength(),
    }

  def extractExternalShell(self, visibility, minimumOpenness=0.08):
    """Select the external shell from computeSurfaceVisibility.

    Keeps the triangles that can be seen from outside from at least the
    minimumOpenness fraction of directions (0 keeps everything visible from
    outside). Returns a dict with the vertices, external triangles and their
    areas, the shell as a vtkPolyData, the model diagonal length and the
    fraction of the surface area that is external.
    """
    from vtk.util import numpy_support
    areas = visibility['areas']
    isExternal = (visibility['openness'] > 0) & (visibility['openness'] >= minimumOpenness) & (areas > 0)
    externalTriangles = visibility['triangles'][isExternal]
    externalAreas = areas[isExternal]
    if len(externalTriangles) == 0:
      raise RuntimeError("No external surface was found on the model. Try a lower minimum openness.")

    shellPolyData = vtk.vtkPolyData()
    shellPoints = vtk.vtkPoints()
    shellPoints.SetData(numpy_support.numpy_to_vtk(np.ascontiguousarray(visibility['vertices']), deep=True))
    shellPolyData.SetPoints(shellPoints)
    cells = vtk.vtkCellArray()
    cells.SetData(numpy_support.numpy_to_vtkIdTypeArray(np.arange(0, 3 * len(externalTriangles) + 1, 3, dtype=np.int64), deep=True),
                  numpy_support.numpy_to_vtkIdTypeArray(np.ascontiguousarray(externalTriangles.ravel(), dtype=np.int64), deep=True))
    shellPolyData.SetPolys(cells)
    cleaner = vtk.vtkCleanPolyData()  # drop the vertices of internal triangles
    cleaner.SetInputData(shellPolyData)
    cleaner.PointMergingOff()
    cleaner.Update()

    externalFraction = float(externalAreas.sum() / areas.sum())
    logging.info("PseudoLMGenerator: external shell is %.1f%% of the surface area (%d of %d triangles)"
                 % (100.0 * externalFraction, len(externalTriangles), len(visibility['triangles'])))
    return {
      'vertices': visibility['vertices'],
      'triangles': externalTriangles,
      'areas': externalAreas,
      'polyData': cleaner.GetOutput(),
      'diagonalLength': visibility['diagonalLength'],
      'externalAreaFraction': externalFraction,
    }

  def sampleExternalShell(self, shell, spacingPercentage, oversampling=25, maxCandidates=3000000):
    """Poisson-disk sample the external shell from extractExternalShell.

    No two returned points are closer than spacingPercentage times the model
    diagonal. Returns an Nx3 numpy array of points on the surface.
    """
    from vtk.util import numpy_support
    radius = spacingPercentage * shell['diagonalLength']
    if not radius > 0:
      raise ValueError("Spacing tolerance must be greater than zero.")
    # A maximal Poisson-disk set of radius r covers about 0.7 * area / r^2 points;
    # the candidates are a dense multiple of that so the result is not limited by
    # the candidate density.
    expectedCount = 0.7 * shell['areas'].sum() / radius ** 2
    candidateCount = int(min(max(oversampling * expectedCount, 20000), maxCandidates))
    if candidateCount == maxCandidates:
      logging.warning("PseudoLMGenerator: spacing is small for this model; spacing evenness may degrade")
    generator = np.random.default_rng(0)
    candidates, _ = self._sampleTriangles(shell['vertices'], shell['triangles'], shell['areas'], candidateCount, generator)

    candidatePolyData = vtk.vtkPolyData()
    candidatePoints = vtk.vtkPoints()
    candidatePoints.SetData(numpy_support.numpy_to_vtk(np.ascontiguousarray(candidates), deep=True))
    candidatePolyData.SetPoints(candidatePoints)
    sampler = vtk.vtkPoissonDiskSampler()
    sampler.SetInputData(candidatePolyData)
    sampler.SetRadius(radius)
    sampler.Update()
    return numpy_support.vtk_to_numpy(sampler.GetOutput().GetPoints().GetData()).astype(np.float64)

  def generateExternalShellLandmarks(self, modelNode, spacingPercentage, minimumOpenness=0.08, visibility=None):
    """Place evenly spaced pseudo-landmarks on the external shell of a model.

    Convenience wrapper for scripting: computes the surface visibility (unless
    it is given) and returns a markups node of semi-landmarks.
    """
    if visibility is None:
      visibility = self.computeSurfaceVisibility(modelNode)
    shell = self.extractExternalShell(visibility, minimumOpenness)
    points = self.sampleExternalShell(shell, spacingPercentage)
    return self.addLandmarksFromArray(points)

  def addLandmarksFromArray(self, pointsArray):
    # Create the "PseudoLandmarks" semi-landmark node from an Nx3 array.
    landmarkNode = slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsFiducialNode', slicer.mrmlScene.GenerateUniqueName("PseudoLandmarks"))
    landmarkNode.CreateDefaultDisplayNodes()
    if len(pointsArray):
      slicer.util.updateMarkupsControlPointsFromArray(landmarkNode, np.ascontiguousarray(pointsArray, dtype=np.float64))
    self.setAllLandmarksType(landmarkNode, True)
    return landmarkNode

  def generateOriginalGeometryTemplate(self, model, spacingPercentage):
    points=model.GetPolyData()
    cleanFilter=vtk.vtkCleanPolyData()
    cleanFilter.SetToleranceIsAbsolute(False)
    cleanFilter.SetTolerance(spacingPercentage)
    cleanFilter.SetInputData(points)
    cleanFilter.Update()
    return cleanFilter.GetOutput()

  def generateEllipseTemplate(self, model, spacingPercentage, scaleFactor):
    [x1,x2,y1,y2,z1,z2] = model.GetPolyData().GetBounds()
    lengthX = abs(x2-x1)
    lengthY = abs(y2-y1)
    lengthZ = abs(z2-z1)
    totalLength = lengthX +lengthY + lengthZ
    sphereSamplingRate = int(math.pi/spacingPercentage)
    ellipseCenter = [((x2-x1)/2)+x1, ((y2-y1)/2)+y1 ,((z2-z1)/2)+z1]

    # Generate an ellipse equation
    ellipse = vtk.vtkParametricEllipsoid()
    ellipse.SetXRadius(scaleFactor*(lengthX/2))
    ellipse.SetYRadius(scaleFactor*(lengthY/2))
    ellipse.SetZRadius(scaleFactor*(lengthZ/2))
    ellipseSource = vtk.vtkParametricFunctionSource()
    ellipseSource.SetParametricFunction(ellipse)
    ellipseSource.SetUResolution(sphereSamplingRate)
    ellipseSource.SetVResolution(sphereSamplingRate)
    ellipseSource.Update()

    #translate to origin
    transform = vtk.vtkTransform()
    transform.Translate(ellipseCenter)
    translateEllipse=vtk.vtkTransformFilter()
    translateEllipse.SetTransform(transform)
    translateEllipse.SetInputData(ellipseSource.GetOutput())
    translateEllipse.Update()

    # Clean up semi-landmarks within tolerance
    cleanFilter=vtk.vtkCleanPolyData()
    cleanFilter.SetToleranceIsAbsolute(False)
    cleanFilter.SetTolerance(spacingPercentage)
    cleanFilter.SetInputData(translateEllipse.GetOutput())
    cleanFilter.Update()

    return cleanFilter.GetOutput()

  def generateSphereTemplate(self, model, spacingPercentage, scaleFactor):
    [x1,x2,y1,y2,z1,z2] = model.GetPolyData().GetBounds()
    lengthX = abs(x2-x1)
    lengthY = abs(y2-y1)
    lengthZ = abs(z2-z1)
    totalLength = lengthX +lengthY + lengthZ
    sphereSamplingRate = int(math.pi/spacingPercentage)
    sphereCenter = [((x2-x1)/2)+x1, ((y2-y1)/2)+y1 ,((z2-z1)/2)+z1]

    # Generate an ellipse equation
    sphere = vtk.vtkSphereSource()
    sphere.SetRadius(scaleFactor*totalLength/6)
    sphere.SetCenter(sphereCenter)
    sphere.SetThetaResolution(sphereSamplingRate)
    sphere.SetPhiResolution(sphereSamplingRate)
    sphere.Update()

    # Clean up semi-landmarks within tolerance
    cleanFilter=vtk.vtkCleanPolyData()
    cleanFilter.SetToleranceIsAbsolute(False)
    cleanFilter.SetTolerance(spacingPercentage)
    cleanFilter.SetInputData(sphere.GetOutput())
    cleanFilter.Update()

    return cleanFilter.GetOutput()

  def process(self, inputVolume, outputVolume, imageThreshold, invert=False, showResult=True):
    """
    Run the processing algorithm.
    Can be used without GUI widget.
    :param inputVolume: volume to be thresholded
    :param outputVolume: thresholding result
    :param imageThreshold: values above/below this threshold will be set to 0
    :param invert: if True then values above the threshold will be set to 0, otherwise values below are set to 0
    :param showResult: show output volume in slice viewers
    """

    if not inputVolume or not outputVolume:
      raise ValueError("Input or output volume is invalid")

    import time
    startTime = time.time()
    logging.info('Processing started')

    # Compute the thresholded output volume using the "Threshold Scalar Volume" CLI module
    cliParams = {
      'InputVolume': inputVolume.GetID(),
      'OutputVolume': outputVolume.GetID(),
      'ThresholdValue' : imageThreshold,
      'ThresholdType' : 'Above' if invert else 'Below'
      }
    cliNode = slicer.cli.run(slicer.modules.thresholdscalarvolume, None, cliParams, wait_for_completion=True, update_display=showResult)
    # We don't need the CLI module node anymore, remove it to not clutter the scene with it
    slicer.mrmlScene.RemoveNode(cliNode)

    stopTime = time.time()
    logging.info(f'Processing completed in {stopTime-startTime:.2f} seconds')


class PseudoLMGeneratorTest(ScriptedLoadableModuleTest):
  """
    This is the test case for your scripted module.
    Uses ScriptedLoadableModuleTest base class, available at:
    https://github.com/Slicer/Slicer/blob/master/Base/Python/slicer/ScriptedLoadableModule.py
    """

  def setUp(self):
    """ Do whatever is needed to reset the state - typically a scene clear will be enough.
      """
    slicer.mrmlScene.Clear(0)

  def runTest(self):
    """Run as few or as many tests as needed here.
      """
    self.setUp()
    self.test_ExternalShell()

  def test_ExternalShell(self):
    """External shell (Poisson-disk) sampling on a sphere that hides a smaller
    sphere inside it: every point must land on the outer sphere, and no two
    points may be closer than the requested spacing.
    """
    from scipy.spatial import cKDTree
    self.delayDisplay("Starting the external shell test")

    outerRadius, innerRadius = 20.0, 8.0
    append = vtk.vtkAppendPolyData()
    for radius in [outerRadius, innerRadius]:
      sphere = vtk.vtkSphereSource()
      sphere.SetRadius(radius)
      sphere.SetThetaResolution(64)
      sphere.SetPhiResolution(64)
      sphere.Update()
      append.AddInputData(sphere.GetOutput())
    append.Update()
    modelNode = slicer.modules.models.logic().AddModel(append.GetOutput())

    logic = PseudoLMGeneratorLogic()
    visibility = logic.computeSurfaceVisibility(modelNode, viewCount=60, renderSize=512)
    # the outer sphere carries 20^2 / (20^2 + 8^2) = 86% of the total area
    shell = logic.extractExternalShell(visibility, minimumOpenness=0.0)
    self.assertAlmostEqual(shell['externalAreaFraction'], outerRadius**2 / (outerRadius**2 + innerRadius**2), delta=0.02)
    # every point on a convex surface is seen from about half of all directions
    self.assertGreater(np.median(visibility['openness'][visibility['openness'] > 0]), 0.3)

    spacingPercentage = 0.05
    landmarkNode = logic.generateExternalShellLandmarks(modelNode, spacingPercentage, visibility=visibility)
    points = slicer.util.arrayFromMarkupsControlPoints(landmarkNode)
    self.assertGreater(len(points), 100)
    distanceFromCenter = np.linalg.norm(points, axis=1)
    self.assertGreater(distanceFromCenter.min(), 0.99 * outerRadius)
    radius = spacingPercentage * modelNode.GetPolyData().GetLength()
    nearestDistances, _ = cKDTree(points).query(points, k=2)
    self.assertGreaterEqual(nearestDistances[:, 1].min(), radius * (1 - 1e-6))
    self.assertEqual(landmarkNode.GetNthControlPointDescription(0), "Semi")

    self.delayDisplay('Test passed')
