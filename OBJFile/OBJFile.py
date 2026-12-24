import logging
import os
import unittest
import vtk, qt, ctk, slicer
from slicer.ScriptedLoadableModule import *
from SubjectHierarchyPlugins import AbstractScriptedSubjectHierarchyPlugin

class OBJFile(ScriptedLoadableModule):
  def __init__(self, parent):
    ScriptedLoadableModule.__init__(self, parent)
    parent.title = 'OBJFile'
    parent.categories = ['Testing.TestCases']
    parent.dependencies = []
    parent.contributors = ["Chi Zhang (SCRI), Steve Pieper (Isomics), A. Murat Maga (UW)"]
    parent.helpText = '''
    This module is used to import OBJ file while automatically map.
    '''
    parent.acknowledgementText = '''
    Thanks to:

    Steve Pieper and Andras Lasso (functions from TextureModel module of SlicerIGT used in this script to map texture)
    '''
    self.parent = parent

    #
    # register subject hierarchy plugin once app is initialized
    #
    def onStartupCompleted():
      from OBJFile import OBJFileSubjectHierarchyPlugin
      scriptedPlugin = slicer.qSlicerSubjectHierarchyScriptedPlugin(None)
      scriptedPlugin.name = "OBJFile"
      scriptedPlugin.setPythonSource(OBJFileSubjectHierarchyPlugin.filePath)
      pluginHandler = slicer.qSlicerSubjectHierarchyPluginHandler.instance()
      pluginHandler.registerPlugin(scriptedPlugin)
    slicer.app.connect("startupCompleted()", onStartupCompleted)

# def _NIfTIFileInstallPackage():
#   try:
#     import conversion
#   except ModuleNotFoundError:
#     slicer.util.pip_install("git+https://github.com/pnlbwh/conversion.git@v2.3")


class OBJFileWidget(ScriptedLoadableModuleWidget):
  def setup(self):
    ScriptedLoadableModuleWidget.setup(self)
    # Default reload&test widgets are enough.
    # Note that reader and writer is not reloaded.

class OBJFileSubjectHierarchyPlugin(AbstractScriptedSubjectHierarchyPlugin):
  """Adds "Show texture" option to the right-click menu of textured models."""

  # Necessary static member to be able to set python source to scripted subject hierarchy plugin
  filePath = __file__

  def __init__(self, scriptedPlugin):
    # Hidden textures: display node ID -> (display node, texture image producer, output port index)
    self.hiddenTextures = {}

    self.showTextureAction = qt.QAction("Show texture", scriptedPlugin)
    self.showTextureAction.objectName = 'ShowTextureAction'
    self.showTextureAction.checkable = True
    self.showTextureAction.connect("triggered(bool)", self.onShowTexture)

    # Release hidden textures of deleted models
    for event in (slicer.vtkMRMLScene.NodeRemovedEvent, slicer.vtkMRMLScene.EndCloseEvent):
      slicer.mrmlScene.AddObserver(event, self.removeUnusedTextures)

  def removeUnusedTextures(self, caller=None, event=None):
    for nodeID, (displayNode, _, _) in list(self.hiddenTextures.items()):
      if slicer.mrmlScene.GetNodeByID(nodeID) is not displayNode:
        del self.hiddenTextures[nodeID]

  def modelDisplayNode(self, itemID):
    """Return display node if the item is a model, None otherwise."""
    shNode = slicer.mrmlScene.GetSubjectHierarchyNode()
    node = shNode.GetItemDataNode(itemID) if shNode and itemID else None
    if not node or not node.IsA("vtkMRMLModelNode"):
      return None
    return node.GetDisplayNode()

  def isTextureShown(self, displayNode):
    return displayNode.GetTextureImageDataConnection() is not None

  def setTextureShown(self, displayNode, show):
    if show == self.isTextureShown(displayNode):
      return
    nodeID = displayNode.GetID()
    if show:
      if nodeID in self.hiddenTextures:
        _, producer, port = self.hiddenTextures.pop(nodeID)
        displayNode.SetTextureImageDataConnection(producer.GetOutputPort(port))
    else:
      # Keep a reference to the producer, because the connection does not keep it alive
      connection = displayNode.GetTextureImageDataConnection()
      self.hiddenTextures[nodeID] = (displayNode, connection.GetProducer(), connection.GetIndex())
      displayNode.SetTextureImageDataConnection(None)

  def onShowTexture(self, checked):
    pluginHandler = slicer.qSlicerSubjectHierarchyPluginHandler.instance()
    displayNode = self.modelDisplayNode(pluginHandler.currentItem())
    if displayNode:
      self.setTextureShown(displayNode, checked)

  def itemContextMenuActions(self):
    return [self.showTextureAction]

  def showContextMenuActionsForItem(self, itemID):
    self.showTextureAction.visible = False
    displayNode = self.modelDisplayNode(itemID)
    if not displayNode:
      return
    shown = self.isTextureShown(displayNode)
    if shown or displayNode.GetID() in self.hiddenTextures:
      self.showTextureAction.checked = shown
      self.showTextureAction.visible = True

class OBJFileFileReader:

  def __init__(self, parent):
    self.parent = parent

  def description(self):
    return 'OBJ textured model'

  def fileType(self):
    return 'OBJ'

  def extensions(self):
    return ['OBJ (*.obj)']

  def canLoadFile(self, filePath):
    return os.path.isfile(filePath) and filePath.lower().endswith('.obj')

  def canLoadFileConfidence(self, filePath):
    # The built-in Model reader has a confidence of 0.54 for .obj files. Be the default
    # choice if the file has a texture, otherwise leave Model as the default.
    if not self.canLoadFile(filePath):
      return 0.0
    try:
      hasTexture = len(self.findTextures(filePath)) > 0
    except Exception as e:
      logging.warning(f"Failed to look up texture of {filePath}: {e}")
      hasTexture = False
    return 0.6 if hasTexture else 0.5

  @staticmethod
  def _findReferencedFile(directory, reference):
    """Return path of the existing file that is referenced in an .obj or .mtl file, None if not found.
    The file name may contain spaces and may be preceded by options (such as "-s 1 1 1"),
    therefore leading words are dropped until an existing file is found.
    """
    words = reference.strip().replace("\\", "/").split(" ")
    for i in range(len(words)):
      name = " ".join(words[i:]).strip().strip('"')
      if not name:
        continue
      # If the original folder is not available then look for the file next to the model
      for candidate in (name, os.path.basename(name)):
        path = os.path.join(directory, candidate)
        if os.path.isfile(path):
          return path
    return None

  @classmethod
  def findMaterialFile(cls, objPath):
    """Return path of the .mtl file of the model, None if not found."""
    objDir = os.path.dirname(objPath)
    # mtllib is in the file header. Only read the beginning because the file may be very large.
    with open(objPath, encoding="utf-8", errors="replace") as f:
      header = f.read(65536)
    for line in header.splitlines():
      words = line.strip().split(None, 1)
      if len(words) == 2 and words[0].lower() == "mtllib":
        mtlPath = cls._findReferencedFile(objDir, words[1])
        if mtlPath:
          return mtlPath
    # Not specified or not found, try the commonly used names
    for mtlPath in (os.path.splitext(objPath)[0] + ".mtl", objPath + ".mtl"):
      if os.path.isfile(mtlPath):
        return mtlPath
    return None

  @classmethod
  def findTextures(cls, objPath):
    """Return list of existing texture image files of the model (empty if there is no texture)."""
    mtlPath = cls.findMaterialFile(objPath)
    if not mtlPath:
      return []
    # Diffuse color map is preferred, ambient color map is only used if there is no diffuse
    textures = {"map_kd": [], "map_ka": []}
    with open(mtlPath, encoding="utf-8", errors="replace") as f:
      for line in f:
        words = line.strip().split(None, 1)
        if len(words) < 2 or words[0].lower() not in textures:
          continue
        texturePath = cls._findReferencedFile(os.path.dirname(mtlPath), words[1])
        if not texturePath:
          logging.warning(f"Texture image specified in {mtlPath} is not found: {words[1]}")
        elif texturePath not in textures[words[0].lower()]:
          textures[words[0].lower()].append(texturePath)
    return textures["map_kd"] or textures["map_ka"]

  @staticmethod
  def applyTexture(modelNode, texturePath):
    import ImageStacks
    logic = ImageStacks.ImageStacksLogic()
    vectorVolNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLVectorVolumeNode")
    try:
      logic.outputQuality = 'full'
      logic.outputGrayscale = False
      logic.filePaths = [texturePath]
      logic.loadVolume(outputNode=vectorVolNode, progressCallback = None)

      modelDisplayNode = modelNode.GetDisplayNode()
      modelDisplayNode.SetBackfaceCulling(0)
      textureImageFlipVert = vtk.vtkImageFlip()
      textureImageFlipVert.SetFilteredAxis(1)
      textureImageFlipVert.SetInputConnection(vectorVolNode.GetImageDataConnection())
      modelDisplayNode.SetTextureImageDataConnection(textureImageFlipVert.GetOutputPort())
    finally:
      slicer.mrmlScene.RemoveNode(vectorVolNode)

  def load(self, properties):
    """
    uses properties:
        fileName - path to the .obj file
    """
    objPath = properties['fileName']
    try:
      modelNode = slicer.util.loadModel(objPath)
    except Exception as e:
      logging.error('Failed to load file: '+str(e))
      import traceback
      traceback.print_exc()
      return False

    # The model is loaded. Missing or invalid texture is not an error, the model is just shown without it.
    try:
      textures = self.findTextures(objPath)
      if textures:
        if len(textures) > 1:
          logging.warning(f"{objPath} uses {len(textures)} texture images but only one can be displayed: {textures[-1]}")
        self.applyTexture(modelNode, textures[-1])
      else:
        logging.info(f"No texture is found for {objPath}, model is loaded without texture.")
    except Exception as e:
      logging.warning(f"Failed to apply texture to {objPath}, model is loaded without texture: {e}")

    self.parent.loadedNodes = [modelNode.GetID()]
    return True
