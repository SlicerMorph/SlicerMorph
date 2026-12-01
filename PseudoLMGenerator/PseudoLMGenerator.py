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
    if self.symmetricModelCache is not None and (currentNode is None or currentNode.GetID() != self.symmetricModelCache['key'][0]):
      self.showOriginalModel()  # it was hidden while its symmetric copy was in use
      self.symmetricModelCache = None  # the symmetric copy stays in the scene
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

    # Second-level option of the symmetry step: make the model itself symmetric first
    self.enforceModelSymmetryCheckBox = qt.QCheckBox()
    self.enforceModelSymmetryCheckBox.checked = True
    self.enforceModelSymmetryCheckBox.enabled = False
    self.enforceModelSymmetryCheckBox.setToolTip("No real specimen is perfectly symmetric, and mirrored points do not lie on the surface of an asymmetric model. "
                                                 "If checked, a symmetric copy of the model is made first, by averaging the model with its mirror image, and the template is built on that copy. "
                                                 "The model is assumed to be complete (no missing parts). Uncheck only if the model is already symmetric, for example an atlas built from images and their mirror images.")
    templateFormLayout.addRow("    Enforce symmetrization of the model", self.enforceModelSymmetryCheckBox)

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
    # the model the template is built on (the selected model or its symmetric
    # copy), the symmetry plane as (origin, normal), and the cached symmetric copy
    self.workingModel = None
    self.symmetryPlane = None
    self.symmetricModelCache = None

    # connections
    self.modelSelector.connect('currentNodeChanged(vtkMRMLNode*)', self.onSelect)
    for templateTypeButton in [self.OriginalType, self.EllipseType, self.SphereType, self.ExternalShellType]:
      templateTypeButton.connect('toggled(bool)', self.onToggleModel)
    for shellParameter in [self.spacingTolerance, self.minimumOpenness]:
      shellParameter.connect('valueChanged(double)', self.onShellParameterChanged)
    self.symmetrizeCheckBox.connect('toggled(bool)', self.onSymmetryOptionChanged)
    self.enforceModelSymmetryCheckBox.connect('toggled(bool)', self.onSymmetryOptionChanged)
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

  def onSymmetryOptionChanged(self):
    # The symmetry options decide which model the template is built on (the
    # selected model or its symmetric copy), so the workflow restarts at
    # "Get subsample number" for every template option.
    self.enforceModelSymmetryCheckBox.enabled = self.symmetrizeCheckBox.checked
    if not (self.symmetrizeCheckBox.checked and self.enforceModelSymmetryCheckBox.checked):
      self.showOriginalModel()
    self.applySphereButton.enabled = False
    self.projectPointsButton.enabled = False
    self.cleanButton.enabled = False

  def showOriginalModel(self):
    # Show the model that a cached symmetric copy was made from, and hide the copy.
    cache = self.symmetricModelCache
    if cache is None:
      return
    originalModel = slicer.mrmlScene.GetNodeByID(cache['key'][0])
    if originalModel and originalModel.GetDisplayNode():
      originalModel.SetDisplayVisibility(True)
    symmetricModel = cache['symmetricModel']
    if slicer.mrmlScene.IsNodePresent(symmetricModel) and symmetricModel.GetDisplayNode():
      symmetricModel.SetDisplayVisibility(False)

  def prepareWorkingModel(self):
    """Choose the model the template is built on, and the symmetry plane.

    Without symmetrization this is the selected model. With it, the symmetry
    plane is detected on the selected model; if "Enforce symmetrization of the
    model" is checked the template is built on a symmetric copy of the model
    (made once and reused), otherwise on the model as it is.
    """
    logic = PseudoLMGeneratorLogic()
    modelNode = self.modelSelector.currentNode()
    self.workingModel = modelNode
    self.symmetryPlane = None
    cache = self.symmetricModelCache
    if cache is not None and not slicer.mrmlScene.IsNodePresent(cache['symmetricModel']):
      cache = self.symmetricModelCache = None
    if not self.symmetrizeCheckBox.checked:
      if cache is not None and cache['symmetricModel'].GetDisplayNode():
        cache['symmetricModel'].SetDisplayVisibility(False)
        modelNode.SetDisplayVisibility(True)
      return

    polyData = modelNode.GetPolyData()
    key = (modelNode.GetID(), polyData.GetMTime())
    spacing = self.spacingTolerance.value / 100 * polyData.GetLength()
    def describe(asymmetry):
      return (f"typical {asymmetry['median']:.3g}, worst areas {asymmetry['percentile95']:.3g} "
              f"({100 * asymmetry['median'] / spacing:.0f}% and {100 * asymmetry['percentile95'] / spacing:.0f}% of the point spacing)")

    if self.enforceModelSymmetryCheckBox.checked:
      if cache is None or cache['key'] != key or cache['polyData'] is not polyData:
        if cache is not None:
          slicer.mrmlScene.RemoveNode(cache['symmetricModel'])  # outdated copy of this model
          self.symmetricModelCache = None
        slicer.app.setOverrideCursor(qt.Qt.WaitCursor)
        try:
          symmetricModel, origin, normal, before, after = logic.symmetrizeModel(modelNode)
        finally:
          slicer.app.restoreOverrideCursor()
        cache = self.symmetricModelCache = {'key': key, 'polyData': polyData, 'symmetricModel': symmetricModel,
                                            'plane': (origin, normal), 'before': before, 'after': after}
      self.workingModel = cache['symmetricModel']
      self.symmetryPlane = cache['plane']
      modelNode.SetDisplayVisibility(False)
      self.workingModel.SetDisplayVisibility(True)
      self.subsampleInfo.insertPlainText(f"Using the symmetric copy {self.workingModel.GetName()}. Left/right mismatch of the model before: {describe(cache['before'])}; after: {describe(cache['after'])}. \n")
    else:
      if cache is not None and cache['symmetricModel'].GetDisplayNode():
        cache['symmetricModel'].SetDisplayVisibility(False)
        modelNode.SetDisplayVisibility(True)
      origin, normal = logic.detectSymmetryPlaneParameters(modelNode)
      self.symmetryPlane = (origin, normal)
      asymmetry = logic.measureModelAsymmetry(modelNode, origin, normal)
      self.subsampleInfo.insertPlainText(f"Left/right mismatch of the model: {describe(asymmetry)}. \n")
      if asymmetry['percentile95'] > 0.25 * spacing:
        self.subsampleInfo.insertPlainText("WARNING: the model is not symmetric, so mirrored points will not lie on its surface. Check 'Enforce symmetrization of the model'. \n")

  def onShellParameterChanged(self):
    # In external shell mode the points are made at "Get subsample number" with
    # the spacing, openness and symmetry setting at that time; after a change,
    # require a rerun so stale points cannot be turned into landmarks.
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
        raise KeyboardInterrupt("Finding the external surface was cancelled.")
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
    try:
      self.prepareWorkingModel()
    except Exception as e:
      slicer.util.errorDisplay(f"Could not prepare the model for symmetrization: {e}")
      return
    if self.EllipseType.isChecked():
      template = logic.generateEllipseTemplate(self.workingModel, spacingPercentage, scaleFactor)
    elif self.SphereType.isChecked():
      template = logic.generateSphereTemplate(self.workingModel, spacingPercentage, scaleFactor)
    elif self.ExternalShellType.isChecked():
      try:
        visibility = self.getSurfaceVisibility(self.workingModel)
        shell = logic.extractExternalShell(visibility, self.minimumOpenness.value/100)
        self.externalShellSymmetricPoints = None
        if self.symmetrizeCheckBox.checked:
          # sample one side and the midline, and mirror: this keeps the spacing
          # even across the midline, unlike symmetrizing a finished point set
          planeOrigin, planeNormal = self.symmetryPlane
          self.externalShellSymmetricPoints = logic.sampleExternalShellSymmetric(shell, spacingPercentage, planeOrigin, planeNormal)
          self.externalShellPoints = np.vstack([block for block in self.externalShellSymmetricPoints if len(block)])
        else:
          self.externalShellPoints = logic.sampleExternalShell(shell, spacingPercentage)
      except KeyboardInterrupt:
        return  # cancelled from the progress dialog: nothing to report
      except Exception as e:
        slicer.util.errorDisplay(f"Could not sample the external shell: {e}")
        return
      self.templatePolyData = shell['polyData']
      self.subsampleInfo.insertPlainText(f'The external shell ({100 * shell["externalAreaFraction"]:.0f}% of the surface area) holds {len(self.externalShellPoints)} evenly spaced points. This is the final number of semi-landmarks. \n')
      if self.externalShellSymmetricPoints is not None:
        sidePoints, _, midlinePoints = self.externalShellSymmetricPoints
        self.subsampleInfo.insertPlainText(f'Symmetric about the auto-detected plane: {len(sidePoints)} left/right pairs + {len(midlinePoints)} midline points. \n')
      self.applySphereButton.enabled = True
      return
    else:
      template = logic.generateOriginalGeometryTemplate(self.workingModel, spacingPercentage)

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
    projectionModel = self.workingModel.GetPolyData()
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
      if self.ExternalShellType.isChecked():
        # the external shell points were already sampled as a symmetric set
        normalNode, inverseNode, midlineNode, symmetricNode = logic.makeSymmetricLandmarkNodes(*self.externalShellSymmetricPoints)
        planeNode = None
      else:
        planeNode = logic.makeSymmetryPlaneNode(*self.symmetryPlane)
        normalNode, inverseNode, midlineNode, symmetricNode = logic.symmetrizeTemplate(self.workingModel, self.sphericalSemiLandmarks, planeNode, spacingPercentage)
      self.sphericalSemiLandmarks.SetDisplayVisibility(False)
      # group the matched sides + midline in a folder named after the joint landmark set
      folderName = symmetricNode.GetName().replace("SymmetricPseudoLandmarks", "SymmetricPseudoLMs")
      self.nestNodesInFolder([normalNode, inverseNode, midlineNode], folderName)
      # show only the combined symmetric landmark set by default; hide the rest
      for node in [self.templateNode, normalNode, inverseNode, midlineNode]:
        node.SetDisplayVisibility(False)
      symmetricNode.SetDisplayVisibility(True)
      if planeNode:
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

  # off-screen render window shared by all calls of _countTriangleViews
  _visibilityRenderContext = None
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
    # Same as detectSymmetryPlaneParameters, returned as a vtkMRMLMarkupsPlaneNode.
    return self.makeSymmetryPlaneNode(*self.detectSymmetryPlaneParameters(modelNode, sampleSize))

  def makeSymmetryPlaneNode(self, origin, normal):
    planeNode = slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsPlaneNode', slicer.mrmlScene.GenerateUniqueName('SymmetryPlane'))
    planeNode.SetNormalWorld(np.asarray(normal, dtype=float).tolist())
    planeNode.SetOriginWorld(np.asarray(origin, dtype=float).tolist())
    return planeNode

  def detectSymmetryPlaneParameters(self, modelNode, sampleSize=40000):
    # Estimate the bilateral (mid-sagittal) symmetry plane automatically, with no
    # manually drawn plane and no assumption about surface orientation. The model
    # is reflected across an initial guess plane and the reflection is rigidly
    # registered back onto the original (reflective ICP); the composed improper
    # transform is the mirror operator, whose eigenvector for eigenvalue -1 is the
    # plane normal. Returns the plane as (origin, normal) numpy arrays.
    points = slicer.util.arrayFromModelPoints(modelNode).astype(float)
    points = points[np.isfinite(points).all(axis=1)]
    center = points.mean(axis=0)
    if len(points) > sampleSize:
      generator = np.random.default_rng(0)
      points = points[generator.choice(len(points), sampleSize, replace=False)]

    # Initial guesses: the planes normal to each bounding-box axis. Each is
    # refined by reflective ICP, and the one whose mirror image fits the model
    # best is kept. (The shortest axis alone is not a safe guess: a skull is
    # often shorter top to bottom than it is wide.)
    target = self._pointsToPolyData(points)
    best = None
    for axis in range(3):
      guessNormal = np.zeros(3)
      guessNormal[axis] = 1.0
      reflectionMatrix = np.eye(4)
      reflectionMatrix[:3, :3] = np.eye(3) - 2.0 * np.outer(guessNormal, guessNormal)
      reflectionMatrix[:3, 3] = 2.0 * float(center @ guessNormal) * guessNormal
      reflected = (reflectionMatrix[:3, :3] @ points.T).T + reflectionMatrix[:3, 3]

      # Rigid ICP: reflected cloud -> original cloud.
      icp = vtk.vtkIterativeClosestPointTransform()
      icp.SetSource(self._pointsToPolyData(reflected))
      icp.SetTarget(target)
      icp.GetLandmarkTransform().SetModeToRigidBody()
      icp.SetMaximumNumberOfIterations(60)
      icp.Update()
      icpMatrix = np.array([[icp.GetMatrix().GetElement(i, j) for j in range(4)] for i in range(4)])

      mirror = icpMatrix @ reflectionMatrix
      mirrored = (mirror[:3, :3] @ points.T).T + mirror[:3, 3]
      misfit = float(np.linalg.norm(mirrored - points[self._nearestPointIndex(points, mirrored)], axis=1).mean())
      if best is None or misfit < best[0]:
        best = (misfit, mirror, guessNormal)
    misfit, mirror, guessNormal = best

    eigenvalues, eigenvectors = np.linalg.eig(mirror[:3, :3])
    normal = np.real(eigenvectors[:, int(np.argmin(eigenvalues.real))])
    normal = normal / np.linalg.norm(normal)
    offset = float(normal @ mirror[:3, 3]) / 2.0
    origin = center - (float(center @ normal) - offset) * normal

    tilt = np.degrees(np.arccos(min(1.0, abs(float(normal @ guessNormal)))))
    logging.info(f"PseudoLMGenerator: auto symmetry plane tilt {tilt:.2f} deg from initial axis, mean mirror misfit {misfit:.4f}")

    return origin, normal

  def _vertexNormals(self, vertices, triangles):
    # Area-weighted vertex normals (direction follows the triangle winding).
    faceNormals = np.cross(vertices[triangles[:, 1]] - vertices[triangles[:, 0]], vertices[triangles[:, 2]] - vertices[triangles[:, 0]])
    faceNormals[~np.isfinite(faceNormals).all(axis=1)] = 0.0
    normals = np.zeros_like(vertices)
    for corner in range(3):
      for axis in range(3):
        normals[:, axis] += np.bincount(triangles[:, corner], weights=faceNormals[:, axis], minlength=len(vertices))
    return normals / np.maximum(np.linalg.norm(normals, axis=1), 1e-300)[:, None]

  def _mirrorGap(self, vertices, triangles, origin, normal):
    # For each vertex, the signed distance (along the surface normal) to the
    # mirror image of the surface, and the direction it is measured along. The
    # mirror image is represented by its vertices and their tangent planes.
    # Vertices whose nearest mirrored vertex faces the other way (the far side
    # of thin bone, or a part with no counterpart) are flagged as not matched.
    normals = self._vertexNormals(vertices, triangles)
    mirroredVertices = vertices - 2.0 * ((vertices - origin) @ normal)[:, None] * normal[None]
    mirroredNormals = normals - 2.0 * (normals @ normal)[:, None] * normal[None]
    nearest = self._nearestPointIndex(mirroredVertices, vertices)
    direction = mirroredNormals[nearest]
    gap = np.einsum('ij,ij->i', mirroredVertices[nearest] - vertices, direction)
    matched = np.einsum('ij,ij->i', normals, direction) > 0.3
    return gap, direction, matched

  def _asymmetrySummary(self, gap, matched):
    values = np.abs(gap[matched]) if matched.any() else np.zeros(1)
    return {'median': float(np.median(values)), 'percentile95': float(np.percentile(values, 95)), 'mean': float(values.mean())}

  def measureModelAsymmetry(self, modelNode, origin, normal):
    """Left/right mismatch of a model about a plane: the distance between the
    surface and its mirror image, as a dict with the median, mean and 95th
    percentile over the surface (in model units)."""
    _, vertices, triangles, _ = self._triangulate(modelNode.GetPolyData())
    finite = np.isfinite(vertices).all(axis=1)
    vertices = np.where(finite[:, None], vertices, vertices[finite].mean(axis=0))
    gap, _, matched = self._mirrorGap(vertices, triangles, np.asarray(origin, dtype=float), np.asarray(normal, dtype=float))
    return self._asymmetrySummary(gap, matched & finite)

  def _smoothThroughSpace(self, points, displacements, weights, sigma):
    # Weighted Gaussian average (width sigma) of displacement vectors given at
    # points, evaluated back at the points. The average is taken through space
    # (on a grid), so both faces of thin bone and neighboring structures move
    # together and the surface does not fold.
    from vtk.util import numpy_support
    cell = sigma / 1.5
    low = points.min(axis=0) - 5.0 * sigma
    dimensions = np.ceil((points.max(axis=0) + 5.0 * sigma - low) / cell).astype(np.int64) + 1
    gridPosition = (points - low) / cell
    base = np.floor(gridPosition).astype(np.int64)
    fraction = gridPosition - base
    cellCount = int(dimensions.prod())
    values = np.column_stack([displacements * weights[:, None], weights])
    grid = np.zeros((cellCount, 4))
    corners = []
    for dz in (0, 1):
      for dy in (0, 1):
        for dx in (0, 1):
          cornerWeight = ((fraction[:, 0] if dx else 1.0 - fraction[:, 0]) * (fraction[:, 1] if dy else 1.0 - fraction[:, 1])
                          * (fraction[:, 2] if dz else 1.0 - fraction[:, 2]))
          cornerIndex = ((base[:, 2] + dz) * dimensions[1] + (base[:, 1] + dy)) * dimensions[0] + (base[:, 0] + dx)
          corners.append((cornerIndex, cornerWeight))
          for component in range(4):
            grid[:, component] += np.bincount(cornerIndex, weights=cornerWeight * values[:, component], minlength=cellCount)
    image = vtk.vtkImageData()
    image.SetDimensions(int(dimensions[0]), int(dimensions[1]), int(dimensions[2]))
    scalars = numpy_support.numpy_to_vtk(grid, deep=True)
    image.GetPointData().SetScalars(scalars)
    smoother = vtk.vtkImageGaussianSmooth()
    smoother.SetInputData(image)
    smoother.SetDimensionality(3)
    smoother.SetStandardDeviations(1.5, 1.5, 1.5)  # in grid cells = sigma
    smoother.SetRadiusFactors(3.0, 3.0, 3.0)
    smoother.Update()
    smoothed = numpy_support.vtk_to_numpy(smoother.GetOutput().GetPointData().GetScalars())
    result = np.zeros((len(points), 4))
    for cornerIndex, cornerWeight in corners:
      result += cornerWeight[:, None] * smoothed[cornerIndex]
    return result[:, :3] / np.maximum(result[:, 3], 1e-12)[:, None]

  def symmetrizeVertices(self, vertices, triangles, origin, normal, smoothingScales=(0.04, 0.02, 0.01, 0.01, 0.005, 0.005, 0.005, 0.005)):
    """Make a surface symmetric about a plane by averaging it with its mirror image.

    In each pass every vertex is moved half of the way to the mirror image of
    the surface; since the mirror image moves the same amount towards it, the
    two meet in the middle. The moves are smoothed through space before they
    are applied, first broadly and then finely (smoothingScales, as fractions
    of the model diagonal), so that the surface deforms without folding. The
    surface is assumed to be complete: a part that exists on one side only
    has nothing to be averaged with.

    Returns the new vertices and the left/right mismatch before and after
    (dicts as returned by measureModelAsymmetry).
    """
    origin = np.asarray(origin, dtype=float)
    normal = np.asarray(normal, dtype=float)
    normal = normal / np.linalg.norm(normal)
    vertices = np.array(vertices, dtype=np.float64)
    diagonal = float(np.linalg.norm(vertices.max(axis=0) - vertices.min(axis=0)))
    before = None
    for scale in smoothingScales:
      gap, direction, matched = self._mirrorGap(vertices, triangles, origin, normal)
      if before is None:
        before = self._asymmetrySummary(gap, matched)
      if not matched.any():
        break
      move = 0.5 * gap[:, None] * direction
      move[~matched] = 0.0
      vertices = vertices + self._smoothThroughSpace(vertices, move, matched.astype(np.float64), scale * diagonal)
    gap, _, matched = self._mirrorGap(vertices, triangles, origin, normal)
    after = self._asymmetrySummary(gap, matched)
    if before is None:
      before = after
    return vertices, before, after

  def symmetrizeModel(self, modelNode, planeOrigin=None, planeNormal=None):
    """Make a symmetric copy of a model by averaging it with its mirror image.

    The symmetry plane is detected automatically unless given. Returns the new
    model node (named <model>_symmetric; same triangles as the input, vertices
    moved), the plane origin and normal, and the left/right mismatch before
    and after. The input model is not changed. The model is assumed to be
    complete and not under a transform.
    """
    from vtk.util import numpy_support
    if planeOrigin is None or planeNormal is None:
      planeOrigin, planeNormal = self.detectSymmetryPlaneParameters(modelNode)
    surface, vertices, triangles, _ = self._triangulate(modelNode.GetPolyData())
    if not np.isfinite(vertices).all():
      raise ValueError("The model has points with invalid coordinates.")
    newVertices, before, after = self.symmetrizeVertices(vertices, triangles, planeOrigin, planeNormal)
    symmetricPolyData = vtk.vtkPolyData()
    symmetricPolyData.DeepCopy(surface)
    symmetricPolyData.GetPoints().SetData(numpy_support.numpy_to_vtk(newVertices, deep=True))
    symmetricPolyData.GetPointData().SetNormals(None)  # normals of the input no longer apply
    symmetricPolyData.GetCellData().SetNormals(None)
    symmetricModel = slicer.modules.models.logic().AddModel(symmetricPolyData)
    symmetricModel.SetName(slicer.mrmlScene.GenerateUniqueName(modelNode.GetName() + "_symmetric"))
    if modelNode.GetDisplayNode() and symmetricModel.GetDisplayNode():
      symmetricModel.GetDisplayNode().SetColor(modelNode.GetDisplayNode().GetColor())
    logging.info(f"PseudoLMGenerator: symmetrized {modelNode.GetName()}: median mismatch {before['median']:.4g} -> {after['median']:.4g}, "
                 f"95th percentile {before['percentile95']:.4g} -> {after['percentile95']:.4g}")
    return symmetricModel, np.asarray(planeOrigin, dtype=float), np.asarray(planeNormal, dtype=float), before, after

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

    return self.makeSymmetricLandmarkNodes(normalPoints, inversePoints, midlinePoints)

  def makeSymmetricLandmarkNodes(self, normalPoints, inversePoints, midlinePoints):
    # Markups nodes for a symmetric set: the two index-matched sides, the
    # midline, and a combined node (normal, inverse, then midline points).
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

    # One off-screen render window is created the first time and then reused
    # for every later call: each new off-screen window holds on to graphics
    # resources, and creating a fresh one per call crashed Slicer after a few
    # calls in one session. (Do not call renderWindow.Finalize() to release it
    # instead; on macOS that leaves Slicer to crash at exit.)
    context = PseudoLMGeneratorLogic._visibilityRenderContext
    if context is None:
      renderWindow = vtk.vtkRenderWindow()
      renderWindow.SetOffScreenRendering(1)
      renderer = vtk.vtkRenderer()
      renderWindow.AddRenderer(renderer)
      mapper = vtk.vtkPolyDataMapper()
      mapper.ScalarVisibilityOff()
      actor = vtk.vtkActor()
      actor.SetMapper(mapper)
      renderer.AddActor(actor)
      renderer.GetActiveCamera().ParallelProjectionOn()
      selector = vtk.vtkHardwareSelector()
      selector.SetRenderer(renderer)
      selector.SetFieldAssociation(vtk.vtkDataObject.FIELD_ASSOCIATION_CELLS)
      context = PseudoLMGeneratorLogic._visibilityRenderContext = (renderWindow, renderer, mapper, selector)
    renderWindow, renderer, mapper, selector = context
    renderWindow.SetSize(renderSize, renderSize)
    mapper.SetInputData(surface)
    camera = renderer.GetActiveCamera()
    camera.SetParallelScale(1.02 * radius)
    try:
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
    finally:
      mapper.SetInputData(vtk.vtkPolyData())  # do not keep the model alive between calls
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
      if not scale > 0:
        break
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

  def _pointCloud(self, points):
    from vtk.util import numpy_support
    polyData = vtk.vtkPolyData()
    vtkPoints = vtk.vtkPoints()
    vtkPoints.SetData(numpy_support.numpy_to_vtk(np.ascontiguousarray(points, dtype=np.float64), deep=True))
    polyData.SetPoints(vtkPoints)
    return polyData

  def _poissonDisk(self, candidates, radius):
    # Subset of the candidate points with no two closer than radius.
    from vtk.util import numpy_support
    if len(candidates) == 0:
      return np.zeros((0, 3))
    sampler = vtk.vtkPoissonDiskSampler()
    sampler.SetInputData(self._pointCloud(candidates))
    sampler.SetRadius(radius)
    sampler.Update()
    return numpy_support.vtk_to_numpy(sampler.GetOutput().GetPoints().GetData()).astype(np.float64)

  def _nearestPointIndex(self, sites, queries):
    # For each query point, the index of the nearest site.
    from vtk.util import numpy_support
    source = self._pointCloud(sites)
    siteIds = numpy_support.numpy_to_vtk(np.arange(len(sites), dtype=np.float64), deep=True)
    siteIds.SetName("siteId")
    source.GetPointData().AddArray(siteIds)
    locator = vtk.vtkStaticPointLocator()
    locator.SetDataSet(source)
    locator.BuildLocator()
    interpolator = vtk.vtkPointInterpolator()
    interpolator.SetInputData(self._pointCloud(queries))
    interpolator.SetSourceData(source)
    interpolator.SetLocator(locator)
    interpolator.SetKernel(vtk.vtkVoronoiKernel())
    interpolator.Update()
    return np.rint(numpy_support.vtk_to_numpy(interpolator.GetOutput().GetPointData().GetArray("siteId"))).astype(np.int64)

  def _hasCloseNeighbor(self, points, radius):
    # True for each point that has another point closer than radius.
    locator = vtk.vtkStaticPointLocator()
    locator.SetDataSet(self._pointCloud(points))
    locator.BuildLocator()
    neighborIds = vtk.vtkIdList()
    tooClose = np.zeros(len(points), dtype=bool)
    for pointIndex in range(len(points)):
      locator.FindPointsWithinRadius(radius, points[pointIndex].tolist(), neighborIds)
      tooClose[pointIndex] = neighborIds.GetNumberOfIds() > 1
    return tooClose

  def _shellCandidates(self, shell, radius, perPoint, maxCandidates, seed):
    # Dense area-uniform random points on the shell: about perPoint for each
    # point of a Poisson-disk set of the given radius (which holds roughly
    # 0.7 * area / radius^2 points).
    expectedCount = 0.7 * shell['areas'].sum() / radius ** 2
    candidateCount = int(min(max(perPoint * expectedCount, 20000), maxCandidates))
    if candidateCount == maxCandidates:
      logging.warning("PseudoLMGenerator: spacing is small for this model; spacing evenness may degrade")
    candidates, _ = self._sampleTriangles(shell['vertices'], shell['triangles'], shell['areas'], candidateCount, np.random.default_rng(seed))
    return candidates

  def _midlineCurvePoints(self, shell, planeOrigin, planeNormal, step):
    # Dense points along the curve where the symmetry plane cuts the shell.
    from vtk.util import numpy_support
    plane = vtk.vtkPlane()
    plane.SetOrigin(*planeOrigin)
    plane.SetNormal(*planeNormal)
    cutter = vtk.vtkCutter()
    cutter.SetInputData(shell['polyData'])
    cutter.SetCutFunction(plane)
    cutter.Update()
    stripper = vtk.vtkTriangleFilter()  # split polylines into two-point segments
    stripper.SetInputData(cutter.GetOutput())
    stripper.Update()
    cut = stripper.GetOutput()
    if cut.GetNumberOfPoints() == 0 or cut.GetNumberOfLines() == 0:
      return np.zeros((0, 3))
    cutPoints = numpy_support.vtk_to_numpy(cut.GetPoints().GetData()).astype(np.float64)
    segments = numpy_support.vtk_to_numpy(cut.GetLines().GetConnectivityArray()).astype(np.int64).reshape(-1, 2)
    segmentStart = cutPoints[segments[:, 0]]
    segmentVector = cutPoints[segments[:, 1]] - segmentStart
    pieces = np.maximum(np.ceil(np.linalg.norm(segmentVector, axis=1) / step), 1).astype(np.int64)
    owner = np.repeat(np.arange(len(segments)), pieces)
    position = (np.arange(len(owner)) - np.repeat(np.cumsum(pieces) - pieces, pieces) + 0.5) / pieces[owner]
    return segmentStart[owner] + position[:, None] * segmentVector[owner]

  def _relaxOnShell(self, shell, radius, points, iterations, mirror=None, midlinePoints=None, midlineCurve=None, candidates=None):
    # Even out the spacing of points on the shell (Lloyd relaxation): each point
    # repeatedly moves to the middle of the patch of surface that is closer to
    # it than to any other point, and is put back on the shell. A move that
    # would bring two points closer than radius is not made, so the minimum
    # spacing of the starting points is kept.
    #
    # For a symmetric set, points holds one side, mirror(points) gives the other
    # side, and midlinePoints lie on the plane and only move along midlineCurve
    # (dense points on the cut of the shell by the plane); candidates must then
    # be restricted to the side of the plane that points is on.
    pointCount = len(points)
    midlineCount = 0 if midlinePoints is None else len(midlinePoints)
    if iterations < 1 or pointCount + midlineCount < 2:
      return points, midlinePoints
    locator = vtk.vtkStaticCellLocator()
    locator.SetDataSet(shell['polyData'])
    locator.BuildLocator()
    closestPoint = [0.0, 0.0, 0.0]
    cellId = vtk.reference(0)
    subId = vtk.reference(0)
    distance2 = vtk.reference(0.0)

    def allSites(sidePoints, midline):
      blocks = [sidePoints]
      if mirror is not None:
        blocks.append(mirror(sidePoints))
      if midlineCount:
        blocks.append(midline)
      return np.vstack(blocks)

    midlineStart = pointCount * (2 if mirror is not None else 1)
    minimumDistance = radius * (1.0 - 1e-6)
    for _ in range(iterations):
      owner = self._nearestPointIndex(allSites(points, midlinePoints), candidates)
      siteCount = midlineStart + midlineCount
      counts = np.bincount(owner, minlength=siteCount)
      centroids = np.column_stack([np.bincount(owner, weights=candidates[:, axis], minlength=siteCount) for axis in range(3)])
      centroids /= np.maximum(counts, 1)[:, None]

      newPoints = points.copy()
      for pointIndex in np.flatnonzero(counts[:pointCount] > 0):
        locator.FindClosestPoint(centroids[pointIndex].tolist(), closestPoint, cellId, subId, distance2)
        newPoints[pointIndex] = closestPoint
      newMidline = midlinePoints
      if midlineCount:
        newMidline = midlinePoints.copy()
        moved = np.flatnonzero(counts[midlineStart:] > 0)
        if len(moved) and len(midlineCurve):
          newMidline[moved] = midlineCurve[self._nearestPointIndex(midlineCurve, centroids[midlineStart + moved])]

      # undo the moves that break the minimum spacing; the previous positions
      # satisfy it, so this ends with a valid set
      for attempt in range(20):
        tooClose = self._hasCloseNeighbor(allSites(newPoints, newMidline), minimumDistance)
        if not tooClose.any():
          break
        undoPoint = tooClose[:pointCount]
        if mirror is not None:
          undoPoint = undoPoint | tooClose[pointCount:midlineStart]
        if attempt == 19:
          undoPoint = np.ones(pointCount, dtype=bool)
        newPoints[undoPoint] = points[undoPoint]
        if midlineCount:
          undoMidline = tooClose[midlineStart:] if attempt < 19 else np.ones(midlineCount, dtype=bool)
          newMidline[undoMidline] = midlinePoints[undoMidline]
      points, midlinePoints = newPoints, newMidline
    return points, midlinePoints

  def sampleExternalShell(self, shell, spacingPercentage, oversampling=25, maxCandidates=3000000, relaxationIterations=20):
    """Evenly spaced points on the external shell from extractExternalShell.

    The points are a Poisson-disk sample (no two points closer than
    spacingPercentage times the model diagonal), then relaxed to even out the
    spacing while keeping that minimum distance (relaxationIterations=0 skips
    this). Returns an Nx3 numpy array of points on the surface.
    """
    radius = spacingPercentage * shell['diagonalLength']
    if not radius > 0:
      raise ValueError("Spacing tolerance must be greater than zero.")
    # The candidates are a dense multiple of the expected number of points so
    # the result is not limited by the candidate density.
    points = self._poissonDisk(self._shellCandidates(shell, radius, oversampling, maxCandidates, 0), radius)
    if relaxationIterations > 0:
      candidates = self._shellCandidates(shell, radius, 4 * oversampling, maxCandidates, 1)
      points, _ = self._relaxOnShell(shell, radius, points, relaxationIterations, candidates=candidates)
    return points

  def sampleExternalShellSymmetric(self, shell, spacingPercentage, planeOrigin, planeNormal, oversampling=25, maxCandidates=3000000, relaxationIterations=20):
    """Evenly spaced, bilaterally symmetric points on the external shell.

    Points are placed on one side of the plane (the side with more external
    surface) and along the curve where the plane cuts the shell; the other side
    is the exact mirror image. Sampling one side and mirroring it, instead of
    symmetrizing a finished point set, keeps the spacing even across the
    midline: no two points of the full set are closer than spacingPercentage
    times the model diagonal. Returns (sidePoints, mirroredPoints,
    midlinePoints); row i of the first two is a left/right pair. The mirrored
    points are not moved onto the surface, so that the pairs stay exact.
    """
    radius = spacingPercentage * shell['diagonalLength']
    if not radius > 0:
      raise ValueError("Spacing tolerance must be greater than zero.")
    planeOrigin = np.asarray(planeOrigin, dtype=float)
    planeNormal = np.asarray(planeNormal, dtype=float)
    planeNormal = planeNormal / np.linalg.norm(planeNormal)

    def signedDistance(pointArray):
      return (pointArray - planeOrigin) @ planeNormal

    def mirror(pointArray):
      return pointArray - 2.0 * signedDistance(pointArray)[:, None] * planeNormal[None]

    candidates = self._shellCandidates(shell, radius, oversampling, maxCandidates, 0)
    if np.count_nonzero(signedDistance(candidates) < 0) > 0.5 * len(candidates):
      planeNormal = -planeNormal  # keep the side with more external surface

    # midline points first, along the cut of the shell by the plane
    midlineCurve = self._midlineCurvePoints(shell, planeOrigin, planeNormal, radius / 20.0)
    midlinePoints = self._poissonDisk(midlineCurve, radius)
    # then one side, at least radius away from the midline points and radius/2
    # from the plane (so that each point is at least radius from its mirror image)
    sideCandidates = candidates[signedDistance(candidates) >= 0.5 * radius]
    if len(midlinePoints) and len(sideCandidates):
      nearestMidline = midlinePoints[self._nearestPointIndex(midlinePoints, sideCandidates)]
      sideCandidates = sideCandidates[np.linalg.norm(sideCandidates - nearestMidline, axis=1) >= radius]
    sidePoints = self._poissonDisk(sideCandidates, radius)
    if len(sidePoints) == 0:
      raise RuntimeError("No external surface was found on either side of the symmetry plane.")

    if relaxationIterations > 0:
      relaxCandidates = self._shellCandidates(shell, radius, 4 * oversampling, maxCandidates, 1)
      relaxCandidates = relaxCandidates[signedDistance(relaxCandidates) >= 0]
      sidePoints, midlinePoints = self._relaxOnShell(shell, radius, sidePoints, relaxationIterations, mirror=mirror,
                                                     midlinePoints=midlinePoints, midlineCurve=midlineCurve, candidates=relaxCandidates)
    return sidePoints, mirror(sidePoints), midlinePoints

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
    self.setUp()
    self.test_SymmetrizeModel()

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

    # relaxation evens out the spacing: the areas of surface nearest to each
    # point vary less than for the plain Poisson-disk points
    shell = logic.extractExternalShell(visibility)
    surfacePoints, _ = logic._sampleTriangles(shell['vertices'], shell['triangles'], shell['areas'], 100000, np.random.default_rng(5))
    def areaVariation(pointSet):
      counts = np.bincount(cKDTree(pointSet).query(surfacePoints)[1], minlength=len(pointSet))
      return counts.std() / counts.mean()
    self.assertLess(areaVariation(points), 0.8 * areaVariation(logic.sampleExternalShell(shell, spacingPercentage, relaxationIterations=0)))

    # symmetric sampling about the plane x = 0.3 (off the mesh vertices)
    planeOrigin, planeNormal = np.array([0.3, 0.0, 0.0]), np.array([1.0, 0.0, 0.0])
    sidePoints, mirroredPoints, midlinePoints = logic.sampleExternalShellSymmetric(shell, spacingPercentage, planeOrigin, planeNormal)
    self.assertGreater(len(sidePoints), 50)
    self.assertGreater(len(midlinePoints), 5)
    self.assertEqual(len(sidePoints), len(mirroredPoints))
    self.assertLess(np.abs(midlinePoints[:, 0] - 0.3).max(), 1e-4)
    self.assertLess(np.abs((sidePoints[:, 0] - 0.3) + (mirroredPoints[:, 0] - 0.3)).max(), 1e-9)
    self.assertLess(np.abs(sidePoints[:, 1:] - mirroredPoints[:, 1:]).max(), 1e-9)
    symmetricPoints = np.vstack([sidePoints, mirroredPoints, midlinePoints])
    nearestDistances, _ = cKDTree(symmetricPoints).query(symmetricPoints, k=2)
    self.assertGreaterEqual(nearestDistances[:, 1].min(), radius * (1 - 1e-5))
    # the two-sided set covers the sphere about as densely as the plain one
    self.assertLess(abs(len(symmetricPoints) - len(points)), 0.1 * len(points))

    # the automatic plane must be the mirror plane even when it is not normal
    # to the shortest axis of the model
    box = vtk.vtkCubeSource()
    box.SetXLength(30.0)
    box.SetYLength(10.0)
    box.SetZLength(20.0)
    bump = vtk.vtkSphereSource()
    bump.SetCenter(9.0, 5.0, 0.0)  # breaks the x and y mirror symmetries, keeps z
    bump.SetRadius(4.0)
    boxAppend = vtk.vtkAppendPolyData()
    boxAppend.AddInputConnection(box.GetOutputPort())
    boxAppend.AddInputConnection(bump.GetOutputPort())
    subdivide = vtk.vtkLinearSubdivisionFilter()
    triangulate = vtk.vtkTriangleFilter()
    triangulate.SetInputConnection(boxAppend.GetOutputPort())
    subdivide.SetInputConnection(triangulate.GetOutputPort())
    subdivide.SetNumberOfSubdivisions(4)
    subdivide.Update()
    boxNode = slicer.modules.models.logic().AddModel(subdivide.GetOutput())
    planeNode = logic.detectSymmetryPlane(boxNode)
    detectedNormal = [0.0, 0.0, 0.0]
    planeNode.GetNormalWorld(detectedNormal)
    self.assertGreater(abs(detectedNormal[2]), 0.99)
    slicer.mrmlScene.RemoveNode(planeNode)
    slicer.mrmlScene.RemoveNode(boxNode)

    self.delayDisplay('Test passed')

  def test_SymmetrizeModel(self):
    """Model symmetrization on an ellipsoid-like shape with a bump on one side
    only: the symmetric copy must match its mirror image much better than the
    input does, without folding, and keep the triangles of the input.
    """
    self.delayDisplay("Starting the model symmetrization test")
    sphere = vtk.vtkSphereSource()
    sphere.SetRadius(1.0)
    sphere.SetThetaResolution(96)
    sphere.SetPhiResolution(96)
    sphere.Update()
    from vtk.util import numpy_support
    points = numpy_support.vtk_to_numpy(sphere.GetOutput().GetPoints().GetData()).astype(np.float64)
    # no mirror symmetry in x or y; symmetric in z except for a bump at z > 0
    points = points * np.array([20.0, 14.0, 10.0])
    points[:, 0] *= np.where(points[:, 0] > 0, 1.3, 1.0)
    points[:, 1] *= np.where(points[:, 1] > 0, 1.2, 1.0)
    bump = 1.5 * np.exp(-((points[:, 0] - 8.0) ** 2 + (points[:, 1] - 3.0) ** 2) / 40.0)
    bumpHeight = np.where(points[:, 2] > 0, bump * points[:, 2] / 10.0, 0.0)
    points[:, 2] += bumpHeight
    polyData = vtk.vtkPolyData()
    polyData.DeepCopy(sphere.GetOutput())
    polyData.GetPoints().SetData(numpy_support.numpy_to_vtk(points, deep=True))
    modelNode = slicer.modules.models.logic().AddModel(polyData)
    modelNode.SetName("asymmetricShape")

    logic = PseudoLMGeneratorLogic()
    symmetricModel, origin, normal, before, after = logic.symmetrizeModel(modelNode)
    self.assertGreater(abs(normal[2]), 0.99)
    self.assertTrue(symmetricModel.GetName().startswith("asymmetricShape_symmetric"))
    self.assertEqual(symmetricModel.GetPolyData().GetNumberOfPolys(), modelNode.GetPolyData().GetNumberOfPolys())
    self.assertGreater(before['percentile95'], 0.3)  # the bump is 1.5 high
    self.assertLess(after['percentile95'], 0.25 * before['percentile95'])
    # measured independently on the result
    self.assertLess(logic.measureModelAsymmetry(symmetricModel, origin, normal)['percentile95'], 0.25 * before['percentile95'])
    # the input model is untouched and no triangle was turned over
    self.assertTrue(np.allclose(slicer.util.arrayFromModelPoints(modelNode), points, atol=1e-5))
    _, oldVertices, triangles, _ = logic._triangulate(modelNode.GetPolyData())
    _, newVertices, _, _ = logic._triangulate(symmetricModel.GetPolyData())
    def faceNormals(vertices):
      return np.cross(vertices[triangles[:, 1]] - vertices[triangles[:, 0]], vertices[triangles[:, 2]] - vertices[triangles[:, 0]])
    self.assertFalse((np.einsum('ij,ij->i', faceNormals(oldVertices), faceNormals(newVertices)) < 0).any())
    # the bump is shared out: about half its height is left at its top
    top = int(np.argmax(bumpHeight))
    remaining = (newVertices[top, 2] - (points[top, 2] - bumpHeight[top])) / bumpHeight[top]
    self.assertGreater(remaining, 0.3)
    self.assertLess(remaining, 0.7)

    self.delayDisplay('Test passed')
